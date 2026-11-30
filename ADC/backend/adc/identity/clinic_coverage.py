from django.utils.timezone import now

from adc.booking.models import Appointment
from adc.clinical.models import Visit
from adc.common.http import ApiProblem
from adc.identity.models import Employee, EmployeeRole
from adc.identity.permissions import staff_scope
from adc.scheduling.models import Shift


def require_dentist_handoff(employee, *, job_code, home_clinic_id, removed_grants):
    """Run under the employee lock used by publication, holds and rescheduling."""
    rows = list(EmployeeRole.objects.filter(employee=employee).values_list(
        "pk", "role__role_code", "scope_clinic_id", "scope_clinic__status",
    ))
    _, before = staff_scope(employee, [row[1:] for row in rows])
    offices = {clinic for role, clinic in before if role == Employee.Job.DENTIST}
    if not offices:
        return
    proposed = Employee(job_code=job_code, home_clinic_id=home_clinic_id)
    _, after = staff_scope(proposed, [row[1:] for row in rows if row[0] not in removed_grants])
    removed_offices = offices - {clinic for role, clinic in after if role == Employee.Job.DENTIST}
    if not removed_offices:
        return

    if (
        Shift.objects.filter(dentist=employee, clinic_id__in=removed_offices, status="PUBLISHED", end_at__gt=now()).exists()
        or Appointment.objects.filter(claim__dentist=employee, claim__clinic_id__in=removed_offices,
                                      status__in=("CONFIRMED", "CHECKED_IN", "IN_TREATMENT")).exists()
        or Visit.objects.filter(main_dentist=employee, appointment__claim__clinic_id__in=removed_offices,
                                status="IN_PROGRESS").exists()
    ):
        raise ApiProblem(409, "RESOURCE_CONFLICT", "该牙医在拟移除的门店仍有排班、预约或接诊待处理，请先安排交接。")
