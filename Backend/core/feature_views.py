"""Super Admin API for switching features on and off."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.services import AuditLogService
from core.features import FEATURES, FEATURES_BY_KEY
from core.models import Branch, FeatureSwitch, Organization, User
from core.permissions import IsSuperAdmin

TARGET_MODELS = {
    FeatureSwitch.Scope.ORGANIZATION: Organization,
    FeatureSwitch.Scope.BRANCH: Branch,
    FeatureSwitch.Scope.USER: User,
}


class FeatureSwitchSerializer(serializers.Serializer):
    scope = serializers.ChoiceField(choices=FeatureSwitch.Scope.choices)
    target_id = serializers.UUIDField()
    feature = serializers.ChoiceField(choices=[(f.key, f.name) for f in FEATURES])
    enabled = serializers.BooleanField(
        allow_null=True, help_text='null removes the switch, so the wider setting applies',
    )

    def validate(self, data):
        if data['scope'] == FeatureSwitch.Scope.USER and not FEATURES_BY_KEY[data['feature']].per_user:
            raise serializers.ValidationError({
                'feature': 'This feature can only be set for a business or a branch.',
            })
        return data


class FeatureSwitchView(APIView):
    """Read or change the switches of one organization, its branches and logins."""

    permission_classes = [IsAuthenticated, IsSuperAdmin]
    serializer_class = FeatureSwitchSerializer

    def get(self, request):
        lookup = serializers.UUIDField().run_validation(request.query_params.get('organization'))
        organization = get_object_or_404(Organization, pk=lookup)
        branches = list(organization.branches.filter(is_active=True))
        users = list(organization.users.filter(is_active=True))
        targets = [organization, *branches, *users]
        saved = {}
        for switch in FeatureSwitch.objects.filter(target_id__in=[t.pk for t in targets]):
            saved.setdefault(str(switch.target_id), {})[switch.feature] = switch.enabled

        def entry(target, name, **extra):
            return {'id': str(target.pk), 'name': name, 'switches': saved.get(str(target.pk), {}), **extra}

        return Response({
            'features': [
                {'key': f.key, 'name': f.name, 'description': f.description,
                 'default': f.default, 'requires': f.requires or None, 'per_user': f.per_user}
                for f in FEATURES
            ],
            'organization': entry(organization, organization.name),
            'branches': [entry(branch, branch.name) for branch in branches],
            'users': [
                entry(user, user.get_full_name() or user.email, email=user.email,
                      role=user.get_role_display())
                for user in users
            ],
        })

    @transaction.atomic
    def post(self, request):
        serializer = FeatureSwitchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target = get_object_or_404(TARGET_MODELS[data['scope']], pk=data['target_id'])
        lookup = {'scope': data['scope'], 'target_id': target.pk, 'feature': data['feature']}
        previous = FeatureSwitch.objects.filter(**lookup).first()
        if data['enabled'] is None:
            FeatureSwitch.objects.filter(**lookup).delete()
        else:
            FeatureSwitch.objects.update_or_create(
                **lookup, defaults={'enabled': data['enabled'], 'updated_by': request.user},
            )
        AuditLogService.log(
            user=request.user, action='FEATURE_SWITCH', model_name=data['scope'].title(),
            object_id=str(target.pk), request=request,
            details={'feature': data['feature'], 'target': str(target)},
            old_values={'enabled': previous.enabled if previous else None},
            new_values={'enabled': data['enabled']},
        )
        return Response({**lookup, 'target_id': str(target.pk), 'enabled': data['enabled']})
