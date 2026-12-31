from django import forms
from django.forms import BaseFormSet, formset_factory
from inventory.forms import ActionForm
from inventory.models import Component


class StockChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, component):
        return f'{component.name} · {component.department.code if component.department_id else "Lab store"} · {component.barcode} · {component.available} {component.unit}'


class RequestLineForm(forms.Form):
    item = StockChoiceField(queryset=Component.objects.filter(available__gt=0).select_related('item_type', 'department').order_by('name', 'pk'), empty_label='Select an in-stock item type')
    quantity = forms.IntegerField(min_value=1, initial=1, max_value=1000000)

    def clean(self):
        from .services import validate_stock
        data = super().clean()
        if data.get('item') is not None and data.get('quantity') is not None:
            validate_stock(data['item'], data['quantity'])
        return data


class BaseRequestLineFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        ids = [form.cleaned_data['item'].pk for form in self.forms if form.cleaned_data]
        if not ids:
            raise forms.ValidationError('Select at least one in-stock item.')
        if len(ids) != len(set(ids)):
            raise forms.ValidationError('Select each department’s item type only once.')


RequestLineFormSet = formset_factory(RequestLineForm, formset=BaseRequestLineFormSet, extra=3, max_num=10, absolute_max=10, validate_max=True)


class StockRequestForm(ActionForm):
    expected_return_date = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    notes = forms.CharField(max_length=400, required=False, label='Purpose / notes', widget=forms.Textarea(attrs={'rows': 3}))


class HandleRequestForm(forms.Form):
    decision = forms.ChoiceField(choices=[('fulfill', 'Issue items'), ('reject', 'Reject')])
    staff_notes = forms.CharField(max_length=400, required=False)
    expected_return_date = forms.DateField(required=False)


class ItemQuantityForm(ActionForm):
    quantity = forms.IntegerField(min_value=1, max_value=1000000, initial=1)
    expected_return_date = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))


class CancelUnitsForm(ActionForm):
    def __init__(self, *args, requisition, **kwargs):
        super().__init__(*args, **kwargs)
        for line in requisition.lines.all():
            if line.remaining_quantity == 0:
                continue
            self.fields[f'line_{line.pk}'] = forms.IntegerField(
                min_value=0, max_value=line.remaining_quantity, required=False, initial=0,
                disabled=line.remaining_quantity == 0,
                label=f'{line.component.name} ({line.component.department.code if line.component.department_id else "Lab store"})',
                help_text=f'{line.remaining_quantity} {line.unit} remaining. Enter how many to cancel.',
            )

    def clean(self):
        data = super().clean()
        if self.is_bound and any(key.startswith('line_') and key not in self.fields and self.data.get(key) not in ('', '0', None) for key in self.data):
            raise forms.ValidationError('The request items have changed. Refresh My requests and cancel units from the correct department request.')
        if not self.errors and not any(value for key, value in data.items() if key.startswith('line_')):
            raise forms.ValidationError('Enter at least one unit to cancel.')
        return data

    def quantities(self):
        return {int(key[5:]): value for key, value in self.cleaned_data.items() if key.startswith('line_') and value}
