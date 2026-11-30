from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from adc.common.http import ApiProblem
from adc.identity.audit import record_event
from adc.identity.clinic_coverage import require_dentist_handoff
from adc.identity.models import AppRole, Clinic, Employee, EmployeeRole, UserAccount
from adc.identity.permissions import ACCESS_ADMIN_ROLE, HQ_ROLES, LOCAL_ROLES, grant_job, staff_job


class Command(BaseCommand):
    help = "Maintain an ADC employee's function permissions and clinic scope using the provisioning account."

    def add_arguments(self, parser):
        parser.add_argument("employee_no")
        parser.add_argument("role_code", choices=sorted(LOCAL_ROLES | HQ_ROLES | {ACCESS_ADMIN_ROLE}))
        parser.add_argument("--clinic-no")
        parser.add_argument("--actor-account-id", type=int)
        parser.add_argument("--revoke", action="store_true")

    def handle(self, *, employee_no, role_code, clinic_no, actor_account_id, revoke, **options):
        if role_code in LOCAL_ROLES and not clinic_no:
            raise CommandError("Clinic job coverage requires --clinic-no.")
        if role_code == ACCESS_ADMIN_ROLE and clinic_no:
            raise CommandError("Access administration must be provisioned without --clinic-no.")
        with transaction.atomic():
            self.change_scope(employee_no, role_code, clinic_no, actor_account_id, revoke)

    def change_scope(self, employee_no, role_code, clinic_no, actor_account_id, revoke):
        try:
            if role_code == ACCESS_ADMIN_ROLE and not revoke:
                role, _ = AppRole.objects.get_or_create(role_code=role_code, defaults={"role_name": "总部权限管理"})
            else:
                role = AppRole.objects.get(role_code=role_code)

            # Global administrator changes share a role lock before any employee lock.
            if role_code == ACCESS_ADMIN_ROLE:
                AppRole.objects.select_for_update().get(pk=role.pk)
            employee = Employee.objects.select_for_update().get(employee_no=employee_no)
            clinic = Clinic.objects.get(clinic_no=clinic_no) if clinic_no else None
        except (Employee.DoesNotExist, AppRole.DoesNotExist, Clinic.DoesNotExist) as exc:
            raise CommandError("The employee, role, or clinic does not exist.") from exc

        grants = EmployeeRole.objects.filter(employee=employee, role=role, scope_clinic=clinic)
        existing = grants.first()
        if (existing is None and revoke) or (existing is not None and not revoke):
            return
        if not revoke:
            rows = list(EmployeeRole.objects.filter(employee=employee).values_list("role__role_code", "scope_clinic_id"))
            job = staff_job(employee.job_code, rows)
            if (job is not None or rows) and job != grant_job(role_code, clinic.pk if clinic else None):
                raise CommandError("This permission is incompatible with the employee's job.")

        if revoke and role_code == ACCESS_ADMIN_ROLE:
            active_admins = UserAccount.objects.filter(
                status="ACTIVE", employee__employeerole__role=role,
                employee__employeerole__scope_clinic__isnull=True,
            ).exclude(employee__status="INACTIVE").select_related("employee").prefetch_related("employee__employeerole_set__role")
            administrator_ids = {
                account.employee_id for account in active_admins
                if staff_job(account.employee.job_code, [
                    (grant.role.role_code, grant.scope_clinic_id) for grant in account.employee.employeerole_set.all()
                ]) == Employee.Job.HEADQUARTERS
            }
            if administrator_ids == {employee.pk}:
                raise CommandError("Cannot revoke the last effective access administrator.")
        if revoke:
            if role_code == Employee.Job.DENTIST:
                try:
                    require_dentist_handoff(employee, job_code=employee.job_code, home_clinic_id=employee.home_clinic_id,
                                            removed_grants={existing.pk})
                except ApiProblem as exc:
                    raise CommandError(str(exc.detail)) from exc
            existing.delete()
        else:
            EmployeeRole.objects.create(employee=employee, role=role, scope_clinic=clinic)
        target = {"role_code": role_code, "clinic_id": str(clinic.pk) if clinic else None}
        record_event(
            account_id=actor_account_id,
            action="EMPLOYEE_SCOPE_CHANGED",
            target_type="employee",
            target_id=employee.pk,
            visible_fields=("role_code", "clinic_id", "granted"),
            before={**target, "granted": revoke},
            after={**target, "granted": not revoke},
        )
