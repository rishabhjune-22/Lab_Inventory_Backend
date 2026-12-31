"""DRF validation adapters reuse the portal's existing domain forms."""
from django.http import QueryDict
from rest_framework import serializers


class FormSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError({'detail': 'Submit a JSON object.'})
        values = QueryDict('', mutable=True)
        for key, value in data.items():
            if isinstance(value, list):
                values.setlist(key, [str(v) for v in value])
            elif value is not None:
                values[key] = str(value)
        self.form = self.context['factory'](values)
        if not self.form.is_valid():
            raise serializers.ValidationError(self.form.errors.get_json_data())
        return self.form.cleaned_data


class SelectionSerializer(serializers.Serializer):
    component = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=1000000)


class RequestSerializer(serializers.Serializer):
    token = serializers.UUIDField()
    notes = serializers.CharField(max_length=400, required=False, allow_blank=True, default='')
    expected_return_date = serializers.DateField(required=False, allow_null=True, default=None)
    lines = SelectionSerializer(many=True, allow_empty=False, max_length=100)


class CheckoutSerializer(serializers.Serializer):
    revision = serializers.UUIDField()
    notes = serializers.CharField(max_length=400, required=False, allow_blank=True, default='')
    expected_return_date = serializers.DateField(required=False, allow_null=True, default=None)
