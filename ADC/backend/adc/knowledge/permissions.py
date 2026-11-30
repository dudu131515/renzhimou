from django.db.models import Q

from adc.common.http import ApiProblem
from adc.identity.models import Clinic, Employee
from adc.identity.permissions import ACCESS_ADMIN_ROLE, HQ_ROLES, LOCAL_ROLES


KNOWLEDGE_ROLES = (*sorted(HQ_ROLES), ACCESS_ADMIN_ROLE, *sorted(LOCAL_ROLES))


def require_staff(principal):
    if principal.channel != "staff" or principal.job_code not in Employee.Job.values:
        raise ApiProblem(403, "PERMISSION_DENIED", "此功能需要有效的员工岗位。")
    return principal.clinic_scope(*KNOWLEDGE_ROLES)


def management_scope(principal):
    scope = require_staff(principal)
    if principal.job_code != Employee.Job.HEADQUARTERS or scope == set():
        raise ApiProblem(403, "PERMISSION_DENIED", "知识库由有相应门店范围的总部员工维护。")
    return scope


def validate_document_clinics(ids, scope):
    unique = sorted(set(ids))
    if scope is not None and (not unique or not set(unique).issubset(scope)):
        raise ApiProblem(403, "PERMISSION_DENIED", "知识文件的适用范围超出当前授权。")
    if unique and Clinic.objects.filter(pk__in=unique, status="ACTIVE").count() != len(unique):
        raise ApiProblem(400, "VALIDATION_ERROR", "请选择有效的在营门店。")
    return unique


def for_management(query, scope):
    return query if scope is None else query.filter(clinic_ids__contained_by=sorted(scope)).exclude(clinic_ids=[])


def for_reading(query, principal, selected=None):
    scope = require_staff(principal)
    if selected is not None:
        selected = set(selected)
        if scope is not None and not selected.issubset(scope):
            raise ApiProblem(403, "PERMISSION_DENIED", "知识检索包含无权访问的门店。")
        scope = selected
    if scope is None:
        return query
    match = Q(clinic_ids=[])
    for clinic_id in scope:
        match |= Q(clinic_ids__contains=[clinic_id])
    return query.filter(match)
