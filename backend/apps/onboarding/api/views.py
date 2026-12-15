from django.contrib.auth.password_validation import validate_password
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.api.views import DeviceInfoSerializer, TokenPairSerializer
from apps.organisations import modules
from apps.organisations.models import Organisation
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
    business_type = serializers.ChoiceField(
        choices=Organisation.BusinessType.choices,
        required=False,
        allow_blank=True,
        default="",
        help_text="Sets which modules start on; blank starts with all of them.",
    )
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


class BusinessTypeSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()
    starts_off = serializers.ListField(child=serializers.CharField(), help_text="Module keys.")


class InstallationSerializer(serializers.Serializer):
    deployment_mode = serializers.CharField()
    signup_open = serializers.BooleanField()
    business_types = BusinessTypeSerializer(many=True)


class InstallationView(APIView):
    """What kind of installation this is, so the sign-in page offers "Create a business"
    only where a business can be created (step 4B.2: never on a local server)."""

    authentication_classes = []
    required_permissions = {"GET": PUBLIC}

    @extend_schema(responses=InstallationSerializer, auth=[])
    def get(self, request):
        from django.conf import settings

        return Response(
            {
                "deployment_mode": settings.DEPLOYMENT_MODE,
                "signup_open": services.signup_allowed(),
                "business_types": modules.business_types(),
            }
        )
