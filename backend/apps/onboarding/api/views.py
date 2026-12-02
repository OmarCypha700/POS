from django.contrib.auth.password_validation import validate_password
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.api.views import DeviceInfoSerializer, TokenPairSerializer
from apps.platform_core.policy import PUBLIC

from .. import services


class SignupSerializer(serializers.Serializer):
    business_name = serializers.CharField(max_length=200)
    owner_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_null=True)
    password = serializers.CharField(trim_whitespace=False, write_only=True)
    currency = serializers.CharField(max_length=3, required=False, default="GHS")
    timezone = serializers.CharField(max_length=50, required=False, default="Africa/Accra")
    branch_name = serializers.CharField(max_length=200, required=False, default="Main branch")
    register_name = serializers.CharField(max_length=200, required=False, default="Till 1")
    device = DeviceInfoSerializer()

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if not attrs.get("email") and not attrs.get("phone"):
            raise serializers.ValidationError("Provide an email address or phone number.")
        attrs["device"].pop("register_id", None)  # the first register is created here
        return attrs


class SignupResponseSerializer(TokenPairSerializer):
    organisation_id = serializers.UUIDField()
    branch_id = serializers.UUIDField()
    register_id = serializers.UUIDField()


class SignupView(APIView):
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"
    required_permissions = {"POST": PUBLIC}

    @extend_schema(request=SignupSerializer, responses={201: SignupResponseSerializer}, auth=[])
    def post(self, request):
        data = SignupSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = services.signup(**data.validated_data)
        return Response(SignupResponseSerializer(result).data, status=status.HTTP_201_CREATED)
