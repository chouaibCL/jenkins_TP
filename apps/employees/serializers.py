from rest_framework import serializers


class BiometricLogSerializer(serializers.Serializer):
    employee_id = serializers.IntegerField()
    timestamp   = serializers.DateTimeField()
    device_id   = serializers.CharField(max_length=64, required=False, default="")
