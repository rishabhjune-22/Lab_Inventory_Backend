"""Department-scoped Reports / Analytics queries and CSV/XLSX exporters."""
import csv
import io
import zipfile
from datetime import date, datetime, timedelta
from xml.sax.saxutils import escape

from django.db.models import Q
from django.utils import timezone

from accounts.models import RequesterProfile
from accounts.services import require_reports_access
from inventory.models import Borrowing, Category, Department, Event, Recipient, SubCategory
from inventory.permissions import staff_department_id


REPORT_HEADERS = [
    'Date issued',
    'Component',
    'Barcode',
    'Category',
    'Sub category',
    'Department',
    'Stock type',
    'ID / Roll no.',
    'Issued to',
    'Course / Category',
    'Branch',
    'Email',
    'Contact no.',
    'Qty issued',
    'Returned',
    'Damaged',
    'Missing',
    'Outstanding',
    'Expected return date',
    'Status',
    'Issued by',
    'Remarks',
]


def _parse_date(raw):
    raw = (raw or '').strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _safe_spreadsheet_text(value):
    text = '' if value is None else str(value)
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text


def _build_requester_maps(rolls):
    if not rolls:
        return {}, {}
    upper_rolls = {r.upper() for r in rolls if r}
    req_by_roll = {}
    for p in RequesterProfile.objects.filter(roll_number__in=list(rolls)).select_related('specialization'):
        req_by_roll[p.roll_number.upper()] = p
    # Case-insensitive catch for any mixed-case rolls not matched above
    missing_upper = upper_rolls - set(req_by_roll.keys())
    if missing_upper:
        for p in RequesterProfile.objects.select_related('specialization').all():
            if p.roll_number.upper() in missing_upper:
                req_by_roll[p.roll_number.upper()] = p
    rec_by_roll = {}
    for r in Recipient.objects.select_related('requester_profile', 'requester_profile__specialization').all():
        if r.identifier.upper() in upper_rolls:
            rec_by_roll[r.identifier.upper()] = r
    return req_by_roll, rec_by_roll


def build_reports_data(user, params):
    require_reports_access(user)
    today = timezone.localdate()
    soon_cutoff = today + timedelta(days=5)

    # Department scoping: superadmin can choose any department; staff is locked to their own.
    dept_param = (params.get('department') or '').strip()
    if user.is_superuser:
        allowed_depts = Department.objects.filter(is_deleted=False).order_by('code')
        selected_dept = dept_param
    else:
        own_dept_id = staff_department_id(user)
        allowed_depts = Department.objects.filter(pk=own_dept_id)
        selected_dept = str(own_dept_id)

    stock_type_filter = (params.get('stock_type') or 'all').strip()
    status_filter = (params.get('status') or 'all').strip()
    category_filter = (params.get('category') or '').strip()
    sub_category_filter = (params.get('sub_category') or '').strip()
    course_filter = (params.get('course') or '').strip()
    date_from = _parse_date(params.get('date_from'))
    date_to = _parse_date(params.get('date_to'))
    q = (params.get('q') or '').strip().lower()

    include_reusable = stock_type_filter in ('all', '', 'reusable')
    include_consumable = stock_type_filter in ('all', '', 'consumable')

    borrowings = []
    consumes = []

    if include_reusable:
        bqs = Borrowing.objects.select_related(
            'component', 'component__item_type', 'component__category', 'component__sub_category', 'component__department',
            'recipient', 'issued_by',
        )
        if selected_dept == 'unassigned':
            bqs = bqs.filter(component__department__isnull=True)
        elif selected_dept.isdigit():
            bqs = bqs.filter(component__department_id=int(selected_dept))
        if category_filter.isdigit():
            bqs = bqs.filter(component__category_id=int(category_filter))
        if sub_category_filter.isdigit():
            bqs = bqs.filter(component__sub_category_id=int(sub_category_filter))
        if date_from:
            bqs = bqs.filter(issued_at__date__gte=date_from)
        if date_to:
            bqs = bqs.filter(issued_at__date__lte=date_to)
        borrowings = list(bqs.order_by('-issued_at', '-pk'))

    if include_consumable:
        eqs = Event.objects.filter(action='consume').select_related(
            'component', 'component__item_type', 'component__category', 'component__sub_category', 'component__department',
            'recipient', 'staff',
        )
        if selected_dept == 'unassigned':
            eqs = eqs.filter(component__department__isnull=True)
        elif selected_dept.isdigit():
            eqs = eqs.filter(component__department_id=int(selected_dept))
        if category_filter.isdigit():
            eqs = eqs.filter(component__category_id=int(category_filter))
        if sub_category_filter.isdigit():
            eqs = eqs.filter(component__sub_category_id=int(sub_category_filter))
        if date_from:
            eqs = eqs.filter(created_at__date__gte=date_from)
        if date_to:
            eqs = eqs.filter(created_at__date__lte=date_to)
        consumes = list(eqs.order_by('-created_at', '-pk'))

    rolls = {b.student_roll for b in borrowings} | {e.student_roll for e in consumes if e.student_roll}
    req_by_roll, rec_by_roll = _build_requester_maps(rolls)

    def resolve_person(roll, recipient):
        key = (roll or '').upper()
        req = req_by_roll.get(key)
        rec = recipient or rec_by_roll.get(key)
        if not req and rec is not None:
            req = getattr(rec, 'requester_profile', None)
        return {
            'requester_id': req.pk if req else None,
            'name': req.full_name if req else (rec.full_name if rec else roll),
            'email': req.email if req else (rec.email if rec else ''),
            'contact_number': req.contact_number if req else '',
            'course': req.course if req else '',
            'branch': req.branch if req else '',
            'specialization': str(req.specialization) if (req and req.specialization_id) else '',
        }

    rows = []
    for b in borrowings:
        person = resolve_person(b.student_roll, b.recipient)
        if b.closed_at:
            row_status, status_label = 'closed', 'Returned / Closed'
        elif b.due_date and b.due_date < today:
            row_status, status_label = 'overdue', 'Overdue'
        elif b.due_date and b.due_date <= soon_cutoff:
            row_status, status_label = 'due_soon', 'Due soon'
        else:
            row_status, status_label = 'open', 'Issued / Open'
        rows.append({
            'key': f'b-{b.pk}',
            'borrowing_id': b.pk,
            'issued_at': b.issued_at,
            'component_id': b.component_id,
            'component_name': b.component.name,
            'barcode': b.component.barcode,
            'category': b.component.category.name if b.component.category_id else '',
            'sub_category': b.component.sub_category.name if b.component.sub_category_id else '',
            'department': b.component.department.name if b.component.department_id else 'Unassigned',
            'department_code': b.component.department.code if b.component.department_id else 'Unassigned',
            'stock_type': 'reusable',
            'stock_type_label': 'Returnable',
            'unit': b.component.unit,
            'roll': b.student_roll,
            **person,
            'quantity': b.quantity,
            'returned': b.returned,
            'damaged': b.damaged,
            'missing': b.missing,
            'outstanding': b.outstanding,
            'due_date': b.due_date.isoformat() if b.due_date else '',
            'status': row_status,
            'status_label': status_label,
            'issued_by': b.issued_by.username,
            'remarks': b.remarks,
        })

    for e in consumes:
        person = resolve_person(e.student_roll, e.recipient)
        rows.append({
            'key': f'e-{e.pk}',
            'borrowing_id': None,
            'issued_at': e.created_at,
            'component_id': e.component_id,
            'component_name': e.component.name,
            'barcode': e.component.barcode,
            'category': e.component.category.name if e.component.category_id else '',
            'sub_category': e.component.sub_category.name if e.component.sub_category_id else '',
            'department': e.component.department.name if e.component.department_id else 'Unassigned',
            'department_code': e.component.department.code if e.component.department_id else 'Unassigned',
            'stock_type': 'consumable',
            'stock_type_label': 'Consumable',
            'unit': e.component.unit,
            'roll': e.student_roll,
            **person,
            'quantity': e.quantity,
            'returned': 0,
            'damaged': 0,
            'missing': 0,
            'outstanding': 0,
            'due_date': '',
            'status': 'consumed',
            'status_label': 'Consumed',
            'issued_by': e.staff.username,
            'remarks': e.details,
        })

    # Apply post-enrichment filters
    filtered = []
    for row in rows:
        if status_filter and status_filter != 'all' and row['status'] != status_filter:
            continue
        if course_filter and row['course'].lower() != course_filter.lower():
            continue
        if q:
            hay = ' '.join([
                row['component_name'], row['barcode'], row['category'], row['sub_category'], row['department'],
                row['department_code'], row['roll'], row['name'], row['email'],
                row['contact_number'], row['course'], row['branch'], row['issued_by'], row['remarks'],
            ]).lower()
            if q not in hay:
                continue
        filtered.append(row)

    filtered.sort(key=lambda r: r['issued_at'], reverse=True)

    summary = {
        'total_records': len(filtered),
        'open_count': sum(1 for r in filtered if r['status'] in ('open', 'due_soon', 'overdue')),
        'overdue_count': sum(1 for r in filtered if r['status'] == 'overdue'),
        'due_soon_count': sum(1 for r in filtered if r['status'] == 'due_soon'),
        'closed_count': sum(1 for r in filtered if r['status'] == 'closed'),
        'consumed_count': sum(1 for r in filtered if r['status'] == 'consumed'),
        'total_issued': sum(r['quantity'] for r in filtered),
        'total_returned': sum(r['returned'] for r in filtered),
        'total_outstanding': sum(r['outstanding'] for r in filtered),
        'total_damaged': sum(r['damaged'] for r in filtered),
        'total_missing': sum(r['missing'] for r in filtered),
    }

    courses = sorted({r['course'] for r in rows if r['course']})
    meta = {
        'can_choose_department': bool(user.is_superuser),
        'selected_department': selected_dept,
        'departments': list(allowed_depts.values('id', 'code', 'name')),
        'categories': list(Category.objects.filter(is_deleted=False).values('id', 'name', 'code')),
        'sub_categories': list(SubCategory.objects.filter(is_deleted=False).values('id', 'category_id', 'name', 'code')),
        'courses': courses,
    }
    return filtered, summary, meta


def row_to_export_cells(row):
    dt = timezone.localtime(row['issued_at']).strftime('%Y-%m-%d %H:%M') if row['issued_at'] else ''
    return [
        dt,
        row['component_name'],
        row['barcode'],
        row['category'],
        row['sub_category'],
        row['department_code'],
        row['stock_type_label'],
        row['roll'],
        row['name'],
        row['course'],
        row['branch'],
        row['email'],
        row['contact_number'],
        row['quantity'],
        row['returned'],
        row['damaged'],
        row['missing'],
        row['outstanding'],
        row['due_date'],
        row['status_label'],
        row['issued_by'],
        row['remarks'],
    ]


def build_csv_bytes(rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(REPORT_HEADERS)
    for row in rows:
        cells = row_to_export_cells(row)
        writer.writerow([
            c if isinstance(c, (int, float)) else _safe_spreadsheet_text(c)
            for c in cells
        ])
    return ('\ufeff' + buf.getvalue()).encode('utf-8')


def _col_letter(idx):
    # 1-indexed column index -> Excel column letters (A, B, ..., Z, AA, ...)
    out = ''
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def build_xlsx_bytes(sheet_name, headers, rows):
    """Minimal pure-Python OOXML .xlsx generator (zero external dependencies)."""
    sheet_title = (sheet_name or 'Report')[:31]
    all_rows = [headers] + [row_to_export_cells(r) for r in rows]

    widths = [max(10, min(42, len(str(h)) + 4)) for h in headers]
    for r in all_rows[1:]:
        for i, val in enumerate(r):
            widths[i] = max(widths[i], min(42, len(str(val)) + 3))

    cols_xml = ''.join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(widths, 1)
    )

    sheet_rows_xml = []
    for r_idx, r_vals in enumerate(all_rows, 1):
        cells_xml = []
        style = '1' if r_idx == 1 else '0'
        for c_idx, val in enumerate(r_vals, 1):
            ref = f'{_col_letter(c_idx)}{r_idx}'
            if r_idx > 1 and isinstance(val, (int, float)) and not isinstance(val, bool):
                cells_xml.append(f'<c r="{ref}" s="{style}"><v>{val}</v></c>')
            else:
                text = escape(_safe_spreadsheet_text(val))
                cells_xml.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t>{text}</t></is></c>')
        sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        '</worksheet>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
        '</fonts>'
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF184A3B"/></patternFill></fill>'
        '</fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        '</cellXfs>'
        '</styleSheet>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(sheet_title)}" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )

    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('[Content_Types].xml', content_types)
        zf.writestr('_rels/.rels', root_rels)
        zf.writestr('xl/workbook.xml', workbook_xml)
        zf.writestr('xl/_rels/workbook.xml.rels', workbook_rels)
        zf.writestr('xl/styles.xml', styles_xml)
        zf.writestr('xl/worksheets/sheet1.xml', sheet_xml)
    return out.getvalue()
