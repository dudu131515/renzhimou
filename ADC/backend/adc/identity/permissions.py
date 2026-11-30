from dataclasses import dataclass

from django.db.models import Exists, OuterRef, Q

from adc.common.http import ApiProblem
from adc.identity.models import Employee, EmployeeRole, UserAccount


ACCESS_ADMIN_ROLE = "HQ_ACCESS_ADMIN"
LOCAL_ROLES = frozenset({"FRONT_DESK", "DENTIST", "CLINIC_MANAGER"})
HQ_ROLES = frozenset({
    "HQ_SCHEDULER", "HQ_CATALOG", "HQ_OPERATIONS_QUERY",
    "HQ_PERFORMANCE_CALCULATE", "HQ_PERFORMANCE_REVIEW", "HQ_PERFORMANCE_CONFIRM",
})


def grant_job(role_code, clinic_id):
    if role_code in LOCAL_ROLES and clinic_id is not None:
        return role_code
    if role_code in HQ_ROLES or (role_code == ACCESS_ADMIN_ROLE and clinic_id is None):
        return Employee.Job.HEADQUARTERS
    return None


def staff_job(assigned_job, grants):
    if assigned_job is not None:
        return assigned_job
    # Older records may have only scoped capabilities. Reuse a single compatible
    # job when it can be inferred without granting access to additional clinics.
    jobs = {grant_job(role, clinic) for role, clinic in grants} - {None}
    return jobs.pop() if len(jobs) == 1 else None


def staff_scope(employee, grant_rows):
    job = staff_job(employee.job_code, [(role, clinic) for role, clinic, _ in grant_rows])
    if job is None:
        return None, frozenset()
    grants = {
        (role, clinic) for role, clinic, status in grant_rows
        if grant_job(role, clinic) == job and (role not in LOCAL_ROLES or status == "ACTIVE")
    }
    if job in LOCAL_ROLES and employee.home_clinic and employee.home_clinic.status == "ACTIVE":
        grants.add((job, employee.home_clinic_id))
    return job, frozenset(grants)


def dentist_clinic_grants():
    other_jobs = EmployeeRole.objects.filter(employee_id=OuterRef("employee_id")).filter(
        Q(role__role_code__in=LOCAL_ROLES - {"DENTIST"}, scope_clinic__isnull=False)
        | Q(role__role_code__in=HQ_ROLES)
        | Q(role__role_code=ACCESS_ADMIN_ROLE, scope_clinic__isnull=True)
    )
    return EmployeeRole.objects.filter(role__role_code="DENTIST", scope_clinic__isnull=False).filter(
        Q(employee__job_code=Employee.Job.DENTIST) | (Q(employee__job_code__isnull=True) & ~Exists(other_jobs))
    )


def dentist_placements(*, clinic_ids=None, dentist_ids=None, active_only=False):
    home = Employee.objects.filter(job_code=Employee.Job.DENTIST, home_clinic__isnull=False)
    extra = dentist_clinic_grants()
    if active_only:
        home = home.filter(status="ACTIVE")
        extra = extra.filter(employee__status="ACTIVE")
    if clinic_ids is not None:
        home = home.filter(home_clinic_id__in=clinic_ids)
        extra = extra.filter(scope_clinic_id__in=clinic_ids)
    if dentist_ids is not None:
        home = home.filter(pk__in=dentist_ids)
        extra = extra.filter(employee_id__in=dentist_ids)
    return home.values_list("pk", "home_clinic_id").union(extra.values_list("employee_id", "scope_clinic_id"))


@dataclass(frozen=True)
class Principal:
    account_id: int
    channel: str
    employee_id: int | None
    patient_id: int | None
    grants: frozenset[tuple[str, int | None]]
    job_code: str | None = None

    @property
    def is_authenticated(self):
        return True

    @property
    def capabilities(self):
        return sorted({
            role for role, clinic in self.grants
            if role in HQ_ROLES or (role in LOCAL_ROLES and clinic is not None)
            or (role == ACCESS_ADMIN_ROLE and clinic is None)
        })

    def clinic_scope(self, *roles):
        allowed_roles = set(roles)
        if ACCESS_ADMIN_ROLE in allowed_roles and (ACCESS_ADMIN_ROLE, None) in self.grants:
            return None
        if any(role in HQ_ROLES & allowed_roles and clinic is None for role, clinic in self.grants):
            return None
        return {
            clinic for role, clinic in self.grants
            if role in (LOCAL_ROLES | HQ_ROLES) & allowed_roles and clinic is not None
        }

    def allows(self, role, clinic_id=None):
        if self.channel != "staff" or role not in self.capabilities:
            return False
        if clinic_id is None:
            return True
        scope = self.clinic_scope(role)
        return scope is None or clinic_id in scope

    def require(self, role, clinic_id=None):
        if not self.allows(role, clinic_id):
            raise ApiProblem(403, "PERMISSION_DENIED", "当前账号不能办理此操作。")


def current_principal(account_id, channel):
    account = UserAccount.objects.select_related("employee__home_clinic").filter(pk=account_id, status="ACTIVE").first()
    if not account:
        return None
    if channel == "staff" and account.employee_id and account.employee.status != "INACTIVE":
        grant_rows = list(EmployeeRole.objects.filter(employee_id=account.employee_id).values_list(
            "role__role_code", "scope_clinic_id", "scope_clinic__status",
        ))
        job, grants = staff_scope(account.employee, grant_rows)
        return Principal(account.pk, "staff", account.employee_id, None, grants, job)
    if channel == "patient" and account.patient_id:
        return Principal(account.pk, "patient", None, account.patient_id, frozenset())
    return None
