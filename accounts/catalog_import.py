"""Import the reviewed official academic snapshot without moving stock or identities."""
import json
import re
from pathlib import Path
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.db import transaction
from inventory.models import Department
from inventory.services import save_catalog
from .models import AcademicBranch, Course, Specialization
from .services import require_superadmin, save_education_option

DATA_FILE = Path(__file__).resolve().parent / 'data' / 'iitbhilai_academics.json'


def normalized(value):
    return re.sub(r'[^a-z0-9]', '', value.replace('&', 'and').casefold())


def read_catalog():
    return json.loads(DATA_FILE.read_text(encoding='utf-8'))


def match_one(records, values, kind):
    keys = {normalized(value) for value in values}
    matches = [record for record in records if normalized(record.name) in keys or (hasattr(record, 'code') and normalized(record.code) in keys)]
    if len(matches) > 1:
        raise ValidationError(f'Multiple existing {kind} records match {values[0]}. Resolve the duplicate aliases before importing; no records were changed.')
    return matches[0] if matches else None


@transaction.atomic
def import_catalog(actor, dry_run=False):
    require_superadmin(actor)
    data = read_catalog()
    counts = {'departments_created': 0, 'branches_created': 0, 'courses_created': 0, 'specializations_created': 0}
    departments = {}
    for entry in data['departments']:
        department = match_one(list(Department.objects.all()), [entry['name'], entry['code'], *entry['aliases']], 'department')
        if department is None:
            department = Department(name=entry['name'], code=entry['code'], description=f'Academic department; official IIT Bhilai catalogue verified {data["verified_on"]}.')
            save_catalog(actor, uuid4(), department)
            counts['departments_created'] += 1
        elif normalized(department.name) not in {normalized(value) for value in [entry['name'], entry['code'], *entry['aliases']]}:
            raise ValidationError(f'Department code {department.code} is already used by a different name. Review it before importing; no records were changed.')
        departments[entry['key']] = department
    branches = {}
    for entry in data['branches']:
        branch = match_one(list(AcademicBranch.objects.all()), [entry['name']], 'branch')
        department = departments.get(entry['department'])
        if branch is None:
            branch = AcademicBranch(name=entry['name'], department=department)
            save_education_option(actor, uuid4(), branch)
            counts['branches_created'] += 1
        elif branch.department_id not in [None, department.pk if department else None]:
            raise ValidationError(f'The existing branch {branch.name} has a conflicting department. No records were changed.')
        elif branch.department_id is None and department is not None:
            branch.department = department
            save_education_option(actor, uuid4(), branch)
        branches[entry['name']] = branch
    courses = {}
    for entry in data['courses']:
        course = match_one(list(Course.objects.all()), [entry['name'], *entry['aliases']], 'course')
        if course is None:
            course = Course(name=entry['name'])
            save_education_option(actor, uuid4(), course)
            counts['courses_created'] += 1
        courses[entry['name']] = course
        for name in entry['branches']:
            branch = branches[name]
            course.branches.add(branch)
            specialization = match_one(list(Specialization.objects.filter(course=course)), [name], 'specialization')
            if specialization is None:
                specialization = Specialization(course=course, name=name, academic_branch=branch)
                save_education_option(actor, uuid4(), specialization)
                counts['specializations_created'] += 1
            elif specialization.academic_branch_id not in [None, branch.pk]:
                raise ValidationError(f'Conflicting branch mapping for {name}. No records were changed.')
            elif specialization.academic_branch_id is None:
                specialization.academic_branch = branch
                save_education_option(actor, uuid4(), specialization)
    for conversion, base in [('M.Sc-Ph.D (Dual Degree)', 'M.Sc'), ('M.Tech-Ph.D (Dual Degree)', 'M.Tech')]:
        courses[conversion].branches.add(*courses[base].branches.all())
    # Preserve every saved profile string. Only fill previously missing catalogue links.
    from .models import RequesterProfile
    for profile in RequesterProfile.objects.filter(branch_option__isnull=True):
        candidates = [branch for branch in branches.values() if normalized(profile.branch) == normalized(branch.name)]
        if not candidates:
            department = match_one(list(departments.values()), [profile.branch], 'department')
            if department:
                candidates = [branch for branch in branches.values() if normalized(branch.name) == normalized(department.name)]
        if len(candidates) == 1:
            profile.branch_option = candidates[0]
            profile.save(update_fields=['branch_option'])
    counts.update(departments_matched=len(departments), branches_matched=len(branches), courses_matched=len(courses), programme_branches=sum(len(c['branches']) for c in data['courses']))
    if dry_run:
        transaction.set_rollback(True)
    return counts
