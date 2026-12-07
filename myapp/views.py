from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.shortcuts import render, redirect
import datetime
from django.utils import timezone
import re
from django.http import JsonResponse
from django.contrib import messages
from django.contrib.auth.models import User, Group
from django.db.models import Q, Max
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from myapp.models import user_table, patient_table, hospitl_table, donor_table, blood_banks_table, blood_requests_table, donation_history_table, donor_response_table, transfusion_table, blood_inventory_table, blood_allocation_table, appointment_table, admin_table
import math
from myapp.location_utils import (
    calculate_distance_km,
    format_distance_str,
    get_coordinates_from_location,
    is_blood_compatible,
    get_compatible_donor_groups,
    get_nearest_hospitals,
    get_nearest_blood_banks,
    get_nearest_donors,
    rank_blood_requests_by_distance,
)



# Create your views here.

def format_units(val):
    """
    Formats a float or int units value into a clean string without trailing zeros,
    rounded to 2 decimal places (e.g. 1.0 -> '1', 1.29 -> '1.29', 2.50 -> '2.5').
    """
    try:
        val = round(float(val), 2)
        if val == int(val):
            return str(int(val))
        return f"{val:.2f}".rstrip('0').rstrip('.')
    except Exception:
        return "0"

def parse_units_required(units_str):
    """
    Parses units required string which can be in units (e.g., '2 Units', '1 Unit', '2', '1.5')
    or in ml (e.g., '350 ml', '700 ml', '500ml', '350').
    1 unit = 350 ml.
    Returns float number of units rounded to 2 decimal places.
    """
    try:
        if not units_str:
            return 1.0
        s = str(units_str).strip().lower()
        # If 'ml' is explicitly present in the string
        if 'ml' in s:
            num_match = re.findall(r'[\d.]+', s)
            if num_match:
                ml_val = float(num_match[0])
                return max(0.1, round(ml_val / 350.0, 2))
            return 1.0
        num_match = re.findall(r'[\d.]+', s)
        if num_match:
            v = float(num_match[0])
            # If value >= 50, it is volume in ml (e.g. 350, 700, 500)
            if v >= 50:
                return max(0.1, round(v / 350.0, 2))
            return max(0.1, round(v, 2))
        return 1.0
    except Exception:
        return 1.0

def convert_to_units(val_str, unit_type=None):
    """
    Converts a donated blood volume/unit string to (units_float, ml_display_str).
    1 unit = 350 ml.
    Handles '350', '450 ml', '1', '2 Units', etc.
    """
    if not val_str:
        return 1.0, "350 ml"
    s = str(val_str).strip().lower()
    is_ml = False
    if unit_type and unit_type.lower() == 'ml':
        is_ml = True
    elif unit_type and unit_type.lower() in ['unit', 'units']:
        is_ml = False
    elif 'ml' in s:
        is_ml = True
    elif 'unit' in s:
        is_ml = False
    else:
        num_match = re.findall(r'[\d.]+', s)
        if num_match:
            v = float(num_match[0])
            if v > 10:
                is_ml = True
            else:
                is_ml = False
        else:
            return 1.0, "350 ml"

    num_match = re.findall(r'[\d.]+', s)
    if not num_match:
        return 1.0, "350 ml"

    v = float(num_match[0])
    if is_ml:
        units = round(v / 350.0, 2)
        ml_display = f"{int(v) if v.is_integer() else v} ml"
    else:
        units = round(v, 2)
        ml_display = f"{int(round(v * 350))} ml"

    return units, ml_display


def get_user_completed_request_deferral(user_or_login, user_tab=None):
    """
    Condition 2: Checks if a patient or donor requested a blood donation request
    and it was marked as COMPLETED within the last 90 days (on date X).
    From date X onwards, because health/medical issues required blood,
    the person cannot donate blood or accept blood requests for 90 days.
    
    Returns:
        (has_completed_req: bool, latest_x_date: date, next_eligible_date: date, days_remaining: int)
    """
    if not user_or_login:
        return False, None, None, 0

    django_user = None
    if isinstance(user_or_login, User):
        django_user = user_or_login
    elif hasattr(user_or_login, 'LOGIN') and isinstance(user_or_login.LOGIN, User):
        django_user = user_or_login.LOGIN

    p_filter = Q()
    if django_user:
        p_filter |= Q(LOGIN=django_user)
        if django_user.email:
            p_filter |= Q(USER__email__iexact=django_user.email)
        if django_user.username:
            p_filter |= Q(LOGIN__username__iexact=django_user.username)
    if user_tab:
        p_filter |= Q(USER=user_tab)
        if hasattr(user_tab, 'email') and user_tab.email:
            p_filter |= Q(USER__email__iexact=user_tab.email)

    patients = list(patient_table.objects.filter(p_filter).distinct()) if p_filter else []
    if not patients:
        return False, None, None, 0

    today = datetime.date.today()
    completed_dates = []

    # 1. Any blood request raised by this patient/donor with status COMPLETED
    for req in blood_requests_table.objects.filter(PATIENT__in=patients, request_status__in=['COMPLETED', 'completed']):
        req_dates = []
        for tx in transfusion_table.objects.filter(BLOOD_REQUEST=req):
            if tx.transfusion_date:
                req_dates.append(tx.transfusion_date)
        for alloc in blood_allocation_table.objects.filter(BLOOD_REQUEST=req):
            if alloc.allocated_at:
                try:
                    req_dates.append(alloc.allocated_at.date())
                except Exception:
                    pass
        for resp in donor_response_table.objects.filter(BLOOD_REQUEST=req, response_status='DONATED'):
            if resp.response_time:
                try:
                    req_dates.append(datetime.datetime.strptime(str(resp.response_time)[:10], '%Y-%m-%d').date())
                except Exception:
                    pass
        for hist in donation_history_table.objects.filter(BLOOD_REQUEST=req):
            if hist.donation_date:
                req_dates.append(hist.donation_date)

        if req_dates:
            completed_dates.append(max(req_dates))
        elif req.required_date:
            completed_dates.append(req.required_date)
        else:
            fallback_date = None
            for date_str in [req.verified_at, req.created_at]:
                if date_str:
                    try:
                        fallback_date = datetime.datetime.strptime(str(date_str)[:10], '%Y-%m-%d').date()
                        break
                    except Exception:
                        pass
            if fallback_date:
                completed_dates.append(fallback_date)
            else:
                completed_dates.append(today)

    # 2. Donor responses where another donor donated blood to this patient
    for resp in donor_response_table.objects.filter(BLOOD_REQUEST__PATIENT__in=patients, response_status__in=['DONATED']):
        parsed_date = None
        if resp.response_time:
            try:
                parsed_date = datetime.datetime.strptime(str(resp.response_time)[:10], '%Y-%m-%d').date()
            except Exception:
                pass
        if not parsed_date and resp.BLOOD_REQUEST.required_date:
            parsed_date = resp.BLOOD_REQUEST.required_date
        if parsed_date:
            completed_dates.append(parsed_date)

    # 3. Donation history records linked to this patient's request
    for hist in donation_history_table.objects.filter(BLOOD_REQUEST__PATIENT__in=patients):
        if hist.donation_date:
            completed_dates.append(hist.donation_date)

    # 4. Blood allocations from blood banks marked USED
    for alloc in blood_allocation_table.objects.filter(BLOOD_REQUEST__PATIENT__in=patients, status='USED'):
        parsed_date = None
        if alloc.allocated_at:
            try:
                parsed_date = alloc.allocated_at.date()
            except Exception:
                pass
        if not parsed_date and alloc.BLOOD_REQUEST.required_date:
            parsed_date = alloc.BLOOD_REQUEST.required_date
        if parsed_date:
            completed_dates.append(parsed_date)

    # 5. Confirmed transfusion records (not drafts, not placeholders)
    for tx in transfusion_table.objects.filter(BLOOD_REQUEST__PATIENT__in=patients):
        req_completed = str(tx.BLOOD_REQUEST.request_status).upper() == 'COMPLETED'
        notes_str = (tx.clinical_notes or '').strip().lower()
        is_draft_or_awaiting = notes_str.startswith('draft') or ('draft' in notes_str) or ('awaiting' in notes_str)
        is_placeholder = tx.donor_id == 'ASSIGNED_DONOR'
        if (req_completed or (not is_draft_or_awaiting and not is_placeholder)) and tx.transfusion_date:
            completed_dates.append(tx.transfusion_date)

    if not completed_dates:
        return False, None, None, 0

    latest_x_date = max(completed_dates)
    days_since = (today - latest_x_date).days
    if 0 <= days_since < 90:
        next_eligible = latest_x_date + datetime.timedelta(days=90)
        days_rem = 90 - days_since
        return True, latest_x_date, next_eligible, days_rem

    return False, latest_x_date, None, 0


# Backwards compatibility alias
get_user_transfusion_deferral = get_user_completed_request_deferral


def get_user_donation_deferral(user_or_login, user_tab=None):
    """
    Condition 1: Checks if the person donated blood within the last 90 days.
    If a person donated blood within the last 90 days, they are ineligible
    for the next 90 days from the donation date.
    
    Returns:
        (has_donated_recently: bool, latest_donation_date: date, next_eligible_date: date, days_remaining: int)
    """
    if not user_or_login:
        return False, None, None, 0

    django_user = None
    if isinstance(user_or_login, User):
        django_user = user_or_login
    elif hasattr(user_or_login, 'LOGIN') and isinstance(user_or_login.LOGIN, User):
        django_user = user_or_login.LOGIN

    d_filter = Q()
    if django_user:
        d_filter |= Q(LOGIN=django_user)
        if django_user.email:
            d_filter |= Q(USER__email__iexact=django_user.email)
        if django_user.username:
            d_filter |= Q(LOGIN__username__iexact=django_user.username)
    if user_tab:
        d_filter |= Q(USER=user_tab)
        if hasattr(user_tab, 'email') and user_tab.email:
            d_filter |= Q(USER__email__iexact=user_tab.email)

    donors = list(donor_table.objects.filter(d_filter).distinct()) if d_filter else []
    today = datetime.date.today()
    donation_dates = []

    for d in donors:
        if d.last_donation_date:
            donation_dates.append(d.last_donation_date)
        for hist in donation_history_table.objects.filter(DONOR=d):
            if hist.donation_date:
                donation_dates.append(hist.donation_date)
        for resp in donor_response_table.objects.filter(DONOR=d, response_status='DONATED'):
            if resp.response_time:
                try:
                    donation_dates.append(datetime.datetime.strptime(str(resp.response_time)[:10], '%Y-%m-%d').date())
                except Exception:
                    pass

    if not donation_dates:
        return False, None, None, 0

    latest_donation = max(donation_dates)
    days_since = (today - latest_donation).days
    if 0 <= days_since < 90:
        next_eligible = latest_donation + datetime.timedelta(days=90)
        days_rem = 90 - days_since
        return True, latest_donation, next_eligible, days_rem

    return False, latest_donation, None, 0


def get_user_eligibility(user_or_login, user_tab=None):
    """
    Comprehensive eligibility evaluator.
    A person is NOT ELIGIBLE in only two conditions:
    1. Condition 1 (Donation Cooldown): The person donated blood within the last 90 days.
       They cannot accept blood requests or donate for 90 days from the donation date.
    2. Condition 2 (Recipient / Completed Request Cooldown): The patient or donor requested
       a blood donation request and it was marked as COMPLETED within the last 90 days (date X).
       Due to health issues requiring blood, they cannot donate blood or accept blood requests
       for 90 days from date X.
       
    In all other cases, the person is ELIGIBLE.
    
    Returns:
        (is_eligible: bool, ineligible_reason: str, next_eligible_date: date, days_remaining: int)
    """
    has_comp_req, x_date, req_next_date, req_days_rem = get_user_completed_request_deferral(user_or_login, user_tab)
    has_donated, don_date, don_next_date, don_days_rem = get_user_donation_deferral(user_or_login, user_tab)

    if has_comp_req and has_donated:
        if req_next_date >= don_next_date:
            reason = (
                f"Your blood request was completed on {x_date.strftime('%b %d, %Y')}. "
                f"Due to medical recovery guidelines, you cannot donate blood or accept blood requests for 90 days "
                f"(until {req_next_date.strftime('%b %d, %Y')})."
            )
            return False, reason, req_next_date, req_days_rem
        else:
            reason = (
                f"You donated blood on {don_date.strftime('%b %d, %Y')}. "
                f"Under medical safety guidelines, you must wait 90 days "
                f"(90-day waiting period until {don_next_date.strftime('%b %d, %Y')}) before you can accept blood requests or donate again."
            )
            return False, reason, don_next_date, don_days_rem

    if has_comp_req:
        reason = (
            f"Your blood request was completed on {x_date.strftime('%b %d, %Y')}. "
            f"Due to medical recovery guidelines, you cannot donate blood or accept blood requests for 90 days "
            f"(until {req_next_date.strftime('%b %d, %Y')})."
        )
        return False, reason, req_next_date, req_days_rem

    if has_donated:
        reason = (
            f"You donated blood on {don_date.strftime('%b %d, %Y')}. "
            f"Under medical safety guidelines, you must wait 90 days "
            f"(90-day waiting period until {don_next_date.strftime('%b %d, %Y')}) before you can accept blood requests or donate again."
        )
        return False, reason, don_next_date, don_days_rem

    # Check if donor profile is explicitly marked as ineligible (e.g. medical reason in test or profile)
    donor = None
    if isinstance(user_or_login, User):
        donor = donor_table.objects.filter(LOGIN=user_or_login).first()
    elif hasattr(user_or_login, 'LOGIN') and isinstance(user_or_login.LOGIN, User):
        donor = donor_table.objects.filter(LOGIN=user_or_login.LOGIN).first()
    if not donor and user_tab:
        donor = donor_table.objects.filter(USER=user_tab).first()

    if donor and (donor.eligibility_status or '').strip().lower() == 'ineligible':
        if don_date is not None or x_date is not None:
            # Had past donation or request that is now >= 90 days ago
            return True, "", None, 0
        return False, "You are currently not eligible to donate.", None, 0

    return True, "", None, 0


def sync_transfusion_deferrals_in_db():
    """
    Scans all available donor and patient accounts in LifeDrop.
    Synchronizes eligibility_status based on:
    1. Donation within last 90 days (Condition 1)
    2. Blood request completed within last 90 days (Condition 2)
    Restores 'eligible' once both 90-day cooldowns have elapsed.
    """
    updated_count = 0
    for donor in donor_table.objects.all():
        is_eligible, _, _, _ = get_user_eligibility(donor.LOGIN, donor.USER)
        expected_status = 'eligible' if is_eligible else 'ineligible'
        if donor.eligibility_status != expected_status:
            donor.eligibility_status = expected_status
            donor.save(update_fields=['eligibility_status'])
            updated_count += 1
    return updated_count


def get_donor_from_identifier(identifier):
    """
    Resolves a donor_table record from various input formats:
    - ID integer: "1", 1
    - Formats: "DONOR001", "DONOR1", "DONOR-1", "D001", "D1", "D-1"
    - Username: "donor_user"
    - User phone: "9876543210"
    - User full name: "John Doe"
    """
    if not identifier:
        return None
    ident = str(identifier).strip()
    if not ident or ident.upper() in ['BB', 'BLOOD_BANK', 'ASSIGNED_DONOR', 'FULFILLED']:
        return None

    # 1. Direct primary key ID match
    if ident.isdigit():
        d = donor_table.objects.filter(id=int(ident)).first()
        if d:
            return d

    # 2. DONOR001 or D001 regex match
    m = re.match(r'^(?:DONOR|D)-?0*(\d+)$', ident, re.IGNORECASE)
    if m:
        d = donor_table.objects.filter(id=int(m.group(1))).first()
        if d:
            return d

    # 3. Username match
    d = donor_table.objects.filter(LOGIN__username=ident).first()
    if d:
        return d

    # 4. User table phone
    if ident.isdigit():
        d = donor_table.objects.filter(USER__phone=int(ident)).first()
        if d:
            return d

    # 5. User table name (case-insensitive)
    d = donor_table.objects.filter(USER__name__iexact=ident).first()
    if d:
        return d

    return None


def cleanup_blood_request_donors(req_obj):
    """
    Cleans up all associated records for a blood request prior to deletion:
    1) Collects all donors who accepted, were assigned, or donated for this blood request.
    2) Restores any RESERVED blood bank inventory allocations and deletes allocation records.
    3) Deletes all transfusion records for this blood request.
    4) Deletes all donation history records for this blood request.
    5) Deletes all donor response records for this blood request.
    6) For each affected donor:
       - If they have remaining donation records in donation_history_table, resets their
         last_donation_date to the latest remaining donation date, and sets eligibility_status
         based on the 90-day cooldown.
       - If they have no other donation records, resets last_donation_date to None and sets
         eligibility_status to 'eligible'.
    """
    if getattr(req_obj, '_cleaned_up', False):
        return
    req_obj._cleaned_up = True

    try:
        affected_donor_ids = set()

        # 1. Collect from donor_response_table
        resp_donor_ids = donor_response_table.objects.filter(
            BLOOD_REQUEST=req_obj
        ).values_list('DONOR_id', flat=True)
        affected_donor_ids.update([d_id for d_id in resp_donor_ids if d_id])

        # 2. Collect from donation_history_table
        hist_donor_ids = donation_history_table.objects.filter(
            BLOOD_REQUEST=req_obj
        ).values_list('DONOR_id', flat=True)
        affected_donor_ids.update([d_id for d_id in hist_donor_ids if d_id])

        # 3. Collect from transfusion_table
        for tx in transfusion_table.objects.filter(BLOOD_REQUEST=req_obj):
            d_obj = get_donor_from_identifier(tx.donor_id)
            if d_obj:
                affected_donor_ids.add(d_obj.id)

        # 4. Restore any RESERVED allocations to blood bank inventory
        active_allocs = blood_allocation_table.objects.filter(BLOOD_REQUEST=req_obj, status='RESERVED')
        for alloc in active_allocs:
            inv_item = blood_inventory_table.objects.filter(
                BLOOD_BANK=alloc.BLOOD_BANK,
                blood_group=alloc.blood_group
            ).first()
            if inv_item:
                try:
                    avail = float(inv_item.units_available)
                except (ValueError, TypeError):
                    avail = 0.0
                inv_item.units_available = format_units(avail + alloc.units_allocated)
                inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                inv_item.save()
        blood_allocation_table.objects.filter(BLOOD_REQUEST=req_obj).delete()

        # 5. Delete transfusion records
        transfusion_table.objects.filter(BLOOD_REQUEST=req_obj).delete()

        # 6. Delete donation history records for this blood request
        donation_history_table.objects.filter(BLOOD_REQUEST=req_obj).delete()

        # 7. Delete donor response records for this blood request
        donor_response_table.objects.filter(BLOOD_REQUEST=req_obj).delete()

        # 8. Reset each affected donor's donation date and restore eligibility
        today = datetime.date.today()
        for d_id in affected_donor_ids:
            donor = donor_table.objects.filter(id=d_id).first()
            if not donor:
                continue

            remaining_donations = donation_history_table.objects.filter(
                DONOR=donor
            ).order_by('-donation_date', '-id')

            latest_donation = remaining_donations.first()
            if latest_donation and latest_donation.donation_date:
                donor.last_donation_date = latest_donation.donation_date
            else:
                donor.last_donation_date = None
            donor.eligibility_status = 'eligible'
            donor.save()

            is_eligible, _, _, _ = get_user_eligibility(donor.LOGIN, donor.USER)
            donor.eligibility_status = 'eligible' if is_eligible else 'ineligible'
            donor.save()

    except Exception:
        pass


def cleanup_blood_request_donors_and_delete(req_obj):
    cleanup_blood_request_donors(req_obj)
    if req_obj.document:
        try:
            req_obj.document.delete(save=False)
        except Exception:
            pass
    req_obj.delete()


@receiver(pre_delete, sender=blood_requests_table)
def pre_delete_blood_request(sender, instance, **kwargs):
    cleanup_blood_request_donors(instance)


def index(request):
    return render(request, 'index.html')


def loginpage(request):
    return render(request,'login.html')


def login_get(request):
    if request.method=="POST":
        username=request.POST["username"]
        password=request.POST["password"]
        user = authenticate(request,username=username,password=password)
        if user is not None:
            if user.groups.filter(name="admin").exists():
                login(request,user)
                return redirect('/myapp/admin_home/')
            elif user.groups.filter(name="patient").exists():
                login(request,user)
                try:
                    patient = patient_table.objects.get(LOGIN=user)
                    if patient.is_first_login:
                        patient.is_first_login = False
                        patient.save()
                        return redirect('/myapp/patient_blood_request/')
                    else:
                        return redirect('/myapp/patient_home/')
                except patient_table.DoesNotExist:
                    return redirect('/myapp/patient_home/')
            elif user.groups.filter(name="donor").exists():
                donor = donor_table.objects.filter(LOGIN=user).first()
                if donor and ((donor.USER and donor.USER.status == 'disabled') or not user.is_active):
                    messages.error(request, "Your donor account has been disabled by the administrator.")
                    return redirect('/myapp/loginpage/')
                login(request,user)
                return redirect('/myapp/donor_home/')
            elif user.groups.filter(name="bloodbank").exists():
                # Enforce admin approval check for blood banks
                bb = blood_banks_table.objects.filter(LOGIN=user).first()
                if bb:
                    if bb.status == 'pending':
                        messages.warning(request, "Your blood bank registration is currently pending administrative verification. You can log in once approved by the administrator.")
                        return redirect('/myapp/loginpage/')
                    elif bb.status in ['rejected', 'suspended']:
                        messages.error(request, "Your blood bank registration has been rejected or suspended by the administrator. Access denied.")
                        return redirect('/myapp/loginpage/')
                    elif bb.status != 'active':
                        messages.warning(request, "Your blood bank account is not active. Access is restricted until approved by the administrator.")
                        return redirect('/myapp/loginpage/')
                login(request,user)
                return redirect('/myapp/bloodbank_home/')
            elif user.groups.filter(name="hospital").exists():
                # Enforce admin approval check for hospitals
                hosp = hospitl_table.objects.filter(LOGIN=user).first()
                if hosp:
                    if hosp.status == 'pending':
                        messages.warning(request, "Your hospital registration is currently pending administrative verification. You will be able to log in once approved by the administrator.")
                        return redirect('/myapp/loginpage/')
                    elif hosp.status == 'rejected':
                        messages.error(request, "Your hospital registration has been rejected by the administrator. Access denied.")
                        return redirect('/myapp/loginpage/')
                    elif hosp.status == 'suspended':
                        messages.error(request, "Your hospital account has been suspended by the administrator. Access is disabled.")
                        return redirect('/myapp/loginpage/')
                    elif hosp.status != 'active':
                        messages.warning(request, "Your hospital account is not active. Access is restricted until approved by the administrator.")
                        return redirect('/myapp/loginpage/')
                login(request,user)
                return redirect('/myapp/hospital_home/')
        else:
            existing_u = User.objects.filter(username=username).first()
            if existing_u and existing_u.check_password(password):
                if hospitl_table.objects.filter(LOGIN=existing_u, status='suspended').exists():
                    messages.error(request, "Your hospital account has been suspended or disabled by the administrator. Access is disabled.")
                    return redirect('/myapp/loginpage/')
                if not existing_u.is_active or user_table.objects.filter(LOGIN=existing_u, status='disabled').exists():
                    messages.error(request, "Your account has been disabled by the administrator.")
                    return redirect('/myapp/loginpage/')
            messages.error(request, "Invalid username or password!")
            return redirect('/myapp/loginpage/')
    return redirect('/myapp/loginpage/')

#################################admin########################

def is_admin_user(user):
    return user.is_authenticated and (user.is_superuser or user.groups.filter(name='admin').exists())

def get_admin_counts():
    return {
        'pending_hospitals_count': hospitl_table.objects.filter(status='pending').count(),
        'pending_bloodbanks_count': blood_banks_table.objects.filter(status='pending').count(),
        'pending_requests_count': blood_requests_table.objects.filter(request_status='pending').count(),
    }

def admin_home(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    total_hospitals = hospitl_table.objects.count()
    total_bloodbanks = blood_banks_table.objects.count()
    total_donors = donor_table.objects.count()
    total_patients = patient_table.objects.count()
    total_requests = blood_requests_table.objects.count()

    pending_hospitals = hospitl_table.objects.filter(status='pending').count()
    pending_bloodbanks = blood_banks_table.objects.filter(status='pending').count()
    eligible_donors = donor_table.objects.filter(eligibility_status__iexact='eligible').count()
    emergency_count = blood_requests_table.objects.filter(emergency='yes').count()

    pending_hospitals_list = hospitl_table.objects.filter(status='pending')[:5]
    pending_bloodbanks_list = blood_banks_table.objects.filter(status='pending')[:5]
    recent_requests = blood_requests_table.objects.order_by('-id')[:5]

    # Aggregated inventory summary across all blood banks
    blood_groups = ['A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-']
    inventory_summary = []
    for bg in blood_groups:
        inv_records = blood_inventory_table.objects.filter(blood_group=bg)
        total_units = 0
        for inv in inv_records:
            try:
                total_units += int(float(inv.units_available))
            except Exception:
                pass
        inventory_summary.append({
            'group': bg,
            'units': total_units
        })

    context = {
        'active_tab': 'dashboard',
        'total_hospitals': total_hospitals,
        'total_bloodbanks': total_bloodbanks,
        'total_donors': total_donors,
        'total_patients': total_patients,
        'total_requests': total_requests,
        'pending_hospitals': pending_hospitals,
        'pending_bloodbanks': pending_bloodbanks,
        'eligible_donors': eligible_donors,
        'emergency_count': emergency_count,
        'pending_hospitals_list': pending_hospitals_list,
        'pending_bloodbanks_list': pending_bloodbanks_list,
        'recent_requests': recent_requests,
        'inventory_summary': inventory_summary,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_home.html', context)


def admin_hospitals(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        hosp_id = request.POST.get('hospital_id')
        action = request.POST.get('action')
        try:
            hosp = hospitl_table.objects.get(id=hosp_id)
            if action in ['approve', 'activate', 'unsuspend', 'enable']:
                hosp.status = 'active'
                if hosp.USER:
                    hosp.USER.status = 'active'
                    hosp.USER.save()
                if hosp.LOGIN:
                    hosp.LOGIN.is_active = True
                    hosp.LOGIN.save()
                hosp.save()
                messages.success(request, f"Hospital '{hosp.hospital_name}' has been verified and activated.")
            elif action in ['suspend', 'disable']:
                hosp.status = 'suspended'
                if hosp.USER:
                    hosp.USER.status = 'suspended'
                    hosp.USER.save()
                if hosp.LOGIN:
                    hosp.LOGIN.is_active = False
                    hosp.LOGIN.save()
                hosp.save()
                messages.warning(request, f"Hospital '{hosp.hospital_name}' has been disabled.")
            elif action == 'toggle_status':
                if hosp.status == 'active':
                    hosp.status = 'suspended'
                    if hosp.USER:
                        hosp.USER.status = 'suspended'
                        hosp.USER.save()
                    if hosp.LOGIN:
                        hosp.LOGIN.is_active = False
                        hosp.LOGIN.save()
                    hosp.save()
                    messages.info(request, f"Hospital '{hosp.hospital_name}' status changed to suspended.")
                else:
                    hosp.status = 'active'
                    if hosp.USER:
                        hosp.USER.status = 'active'
                        hosp.USER.save()
                    if hosp.LOGIN:
                        hosp.LOGIN.is_active = True
                        hosp.LOGIN.save()
                    hosp.save()
                    messages.info(request, f"Hospital '{hosp.hospital_name}' status changed to active.")
            elif action == 'pending':
                hosp.status = 'pending'
                if hosp.USER:
                    hosp.USER.status = 'pending'
                    hosp.USER.save()
                hosp.save()
                messages.info(request, f"Hospital '{hosp.hospital_name}' marked as pending review.")
            elif action == 'reject':
                hosp.status = 'rejected'
                if hosp.USER:
                    hosp.USER.status = 'rejected'
                    hosp.USER.save()
                hosp.save()
                messages.warning(request, f"Hospital '{hosp.hospital_name}' has been rejected.")
            elif action == 'delete':
                name = hosp.hospital_name
                hosp.delete()
                messages.info(request, f"Hospital '{name}' record has been deleted.")
        except hospitl_table.DoesNotExist:
            messages.error(request, "Hospital record not found.")
        return redirect('/myapp/admin_hospitals/')

    status_filter = request.GET.get('status', 'all').strip().lower()
    search_query = request.GET.get('search', '').strip()

    queryset = hospitl_table.objects.all().order_by('-id')
    if status_filter and status_filter != 'all':
        if status_filter in ['suspended', 'disabled']:
            queryset = queryset.filter(Q(status='suspended') | Q(status='disabled'))
        else:
            queryset = queryset.filter(status=status_filter)
    if search_query:
        queryset = queryset.filter(
            Q(hospital_name__icontains=search_query) |
            Q(license_number__icontains=search_query) |
            Q(address__icontains=search_query)
        )

    total_hospitals = hospitl_table.objects.count()
    approved_count = hospitl_table.objects.filter(status='active').count()
    pending_count = hospitl_table.objects.filter(status='pending').count()
    suspended_count = hospitl_table.objects.filter(status='suspended').count()
    rejected_count = hospitl_table.objects.filter(status='rejected').count()

    context = {
        'active_tab': 'hospitals',
        'hospitals': queryset,
        'total_hospitals': total_hospitals,
        'approved_count': approved_count,
        'pending_count': pending_count,
        'suspended_count': suspended_count,
        'rejected_count': rejected_count,
        'current_status': status_filter,
        'search_query': search_query,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_hospitals.html', context)


def admin_bloodbanks(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        bb_id = request.POST.get('blood_bank_id')
        action = request.POST.get('action')
        try:
            bb = blood_banks_table.objects.get(id=bb_id)
            if action == 'approve':
                bb.status = 'active'
                bb.save()
                messages.success(request, f"Blood Bank '{bb.blood_bank_name}' has been verified and activated.")
            elif action == 'reject':
                bb.status = 'rejected'
                bb.save()
                messages.warning(request, f"Blood Bank '{bb.blood_bank_name}' has been rejected.")
            elif action == 'pending':
                bb.status = 'pending'
                bb.save()
                messages.info(request, f"Blood Bank '{bb.blood_bank_name}' marked as pending review.")
            elif action == 'toggle_status':
                bb.status = 'suspended' if bb.status == 'active' else 'active'
                bb.save()
                messages.info(request, f"Blood Bank '{bb.blood_bank_name}' status changed to {bb.status}.")
        except blood_banks_table.DoesNotExist:
            messages.error(request, "Blood Bank record not found.")
        return redirect('/myapp/admin_bloodbanks/')

    status_filter = request.GET.get('status', 'all').strip().lower()
    search_query = request.GET.get('search', '').strip()

    queryset = blood_banks_table.objects.all().order_by('-id')
    if status_filter and status_filter != 'all':
        queryset = queryset.filter(status=status_filter)
    if search_query:
        queryset = queryset.filter(
            Q(blood_bank_name__icontains=search_query) |
            Q(license_number__icontains=search_query) |
            Q(address__icontains=search_query)
        )

    total_bloodbanks = blood_banks_table.objects.count()
    total_donors = donor_table.objects.count()

    context = {
        'active_tab': 'bloodbanks',
        'blood_banks': queryset,
        'total_bloodbanks': total_bloodbanks,
        'total_donors': total_donors,
        'current_status': status_filter,
        'search_query': search_query,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_bloodbanks.html', context)


def admin_donors(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        donor_id = request.POST.get('donor_id')
        action = request.POST.get('action')
        try:
            dn = donor_table.objects.get(id=donor_id)
            if action == 'toggle_eligibility':
                curr_status = (dn.eligibility_status or '').strip().lower()
                dn.eligibility_status = 'ineligible' if curr_status == 'eligible' else 'eligible'
                dn.save()
                messages.success(request, f"Eligibility for {dn.USER.name} updated to {dn.eligibility_status.capitalize()}.")
            elif action in ['disable', 'enable', 'toggle_status', 'approve', 'reject', 'pending']:
                is_disabled = (dn.USER and dn.USER.status in ['disabled', 'suspended']) or (dn.LOGIN and not dn.LOGIN.is_active)
                if action in ['disable', 'reject'] or (action == 'toggle_status' and not is_disabled):
                    if dn.USER:
                        dn.USER.status = 'disabled'
                        dn.USER.save()
                    if dn.LOGIN:
                        dn.LOGIN.is_active = False
                        dn.LOGIN.save()
                    messages.warning(request, f"Donor '{dn.USER.name if dn.USER else dn.LOGIN.username}' status changed to suspended.")
                elif action in ['enable', 'approve', 'activate'] or (action == 'toggle_status' and is_disabled):
                    if dn.USER:
                        dn.USER.status = 'active'
                        dn.USER.save()
                    if dn.LOGIN:
                        dn.LOGIN.is_active = True
                        dn.LOGIN.save()
                    messages.success(request, f"Donor '{dn.USER.name if dn.USER else dn.LOGIN.username}' has been verified and activated.")
                elif action == 'pending':
                    if dn.USER:
                        dn.USER.status = 'pending'
                        dn.USER.save()
                    messages.info(request, f"Donor '{dn.USER.name if dn.USER else dn.LOGIN.username}' marked as pending review.")
        except donor_table.DoesNotExist:
            messages.error(request, "Donor record not found.")
        return redirect('/myapp/admin_donors/')

    bg_filter = request.GET.get('bg', '').strip()
    eligibility_filter = request.GET.get('eligibility', '').strip().lower()
    status_filter = request.GET.get('status', '').strip().lower()
    search_query = request.GET.get('search', '').strip()

    queryset = donor_table.objects.all().order_by('-id')
    if bg_filter:
        queryset = queryset.filter(blood_group__iexact=bg_filter)
    if status_filter == 'active':
        queryset = queryset.filter(USER__status='active')
    elif status_filter == 'disabled':
        queryset = queryset.filter(Q(USER__status='disabled') | Q(LOGIN__is_active=False))
    if search_query:
        queryset = queryset.filter(
            Q(USER__name__icontains=search_query) |
            Q(blood_group__icontains=search_query) |
            Q(address__icontains=search_query)
        )

    # Access each donor's account and evaluate medical eligibility (age >= 18, 90-day donation cooldown)
    today = datetime.date.today()
    for d in queryset:
        d.is_disabled = (d.USER and d.USER.status == 'disabled') or (d.LOGIN and not d.LOGIN.is_active)
        if d.dob:
            d.calculated_age = today.year - d.dob.year - ((today.month, today.day) < (d.dob.month, d.dob.day))
        else:
            d.calculated_age = None

        d.days_since_donation = (today - d.last_donation_date).days if d.last_donation_date else None
        stored = (d.eligibility_status or '').strip().lower()

        is_med_eligible, med_reason, _, days_rem = get_user_eligibility(d.LOGIN, d.USER)

        if d.calculated_age is not None and d.calculated_age < 18:
            d.is_eligible = False
            d.eligibility_detail = "Under 18 years old"
        elif not is_med_eligible:
            d.is_eligible = False
            if "request was completed" in med_reason or "recovery" in med_reason:
                d.eligibility_detail = f"Blood received/request completed ({days_rem} days remaining)"
            else:
                d.eligibility_detail = f"Donated recently ({days_rem} days remaining)"
        else:
            d.is_eligible = True
            d.eligibility_detail = ""

        # Synchronize stored status with account medical eligibility
        expected_status = 'eligible' if d.is_eligible else 'ineligible'
        if stored != expected_status:
            d.eligibility_status = expected_status
            d.save(update_fields=['eligibility_status'])

    # Apply eligibility filter if requested
    if eligibility_filter:
        if eligibility_filter == 'eligible':
            queryset = [d for d in queryset if d.is_eligible]
        elif eligibility_filter == 'ineligible':
            queryset = [d for d in queryset if not d.is_eligible]

    total_donors = donor_table.objects.count()
    active_donors = donor_table.objects.filter(USER__status='active').count()
    disabled_donors = donor_table.objects.filter(Q(USER__status='disabled') | Q(LOGIN__is_active=False)).count()
    eligible_donors = donor_table.objects.filter(eligibility_status__iexact='eligible').count()
    ineligible_donors = total_donors - eligible_donors
    total_bloodbanks = blood_banks_table.objects.count()
    all_blood_groups = ['A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-']

    context = {
        'active_tab': 'donors',
        'donors': queryset,
        'total_donors': total_donors,
        'active_donors': active_donors,
        'disabled_donors': disabled_donors,
        'eligible_donors': eligible_donors,
        'ineligible_donors': ineligible_donors,
        'total_bloodbanks': total_bloodbanks,
        'all_blood_groups': all_blood_groups,
        'selected_bg': bg_filter,
        'selected_eligibility': eligibility_filter,
        'selected_status': status_filter,
        'search_query': search_query,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_donors.html', context)


def admin_requests(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        req_id = request.POST.get('request_id')
        action = request.POST.get('action')
        try:
            req_obj = blood_requests_table.objects.get(id=req_id)
            if action == 'approve':
                req_obj.request_status = 'APPROVED'
                req_obj.verified_at = str(datetime.date.today())
                req_obj.save()
                messages.success(request, f"Request REQ{req_obj.id:04d} approved.")
            elif action == 'reject':
                req_obj.request_status = 'rejected'
                req_obj.save()
                messages.warning(request, f"Request REQ{req_obj.id:04d} rejected.")
            elif action == 'complete':
                req_obj.request_status = 'completed'
                req_obj.save()
                messages.success(request, f"Request REQ{req_obj.id:04d} marked as completed.")
            elif action == 'delete':
                code = f"REQ{req_obj.id:04d}"
                cleanup_blood_request_donors_and_delete(req_obj)
                messages.info(request, f"Request {code} deleted.")
        except blood_requests_table.DoesNotExist:
            messages.error(request, "Blood request not found.")
        return redirect('/myapp/admin_requests/')

    status_filter = request.GET.get('status', 'all').strip().lower()
    emergency_filter = request.GET.get('emergency', '').strip().lower()
    search_query = request.GET.get('search', '').strip()

    queryset = blood_requests_table.objects.all().order_by('-id')
    if status_filter and status_filter != 'all':
        if status_filter == 'active':
            queryset = queryset.filter(request_status__in=['active', 'approved', 'DISPATCHED'])
        else:
            queryset = queryset.filter(request_status__iexact=status_filter)
    if emergency_filter == 'yes':
        queryset = queryset.filter(emergency='yes')
    if search_query:
        num_query = re.findall(r'\d+', search_query)
        if num_query:
            queryset = queryset.filter(
                Q(id=int(num_query[0])) |
                Q(patient_name__icontains=search_query) |
                Q(PATIENT__name__icontains=search_query) |
                Q(HOSPITAL__hospital_name__icontains=search_query) |
                Q(blood_group__icontains=search_query)
            )
        else:
            queryset = queryset.filter(
                Q(patient_name__icontains=search_query) |
                Q(PATIENT__name__icontains=search_query) |
                Q(HOSPITAL__hospital_name__icontains=search_query) |
                Q(blood_group__icontains=search_query)
            )

    total_requests = blood_requests_table.objects.count()
    pending_requests = blood_requests_table.objects.filter(request_status='pending').count()
    active_requests = blood_requests_table.objects.filter(request_status__in=['active', 'approved', 'DISPATCHED']).count()
    completed_requests = blood_requests_table.objects.filter(request_status__icontains='completed').count()

    context = {
        'active_tab': 'requests',
        'requests_list': queryset,
        'total_requests': total_requests,
        'pending_requests': pending_requests,
        'active_requests': active_requests,
        'completed_requests': completed_requests,
        'current_status': status_filter,
        'search_query': search_query,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_requests.html', context)


def admin_reports(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    total_requests = blood_requests_table.objects.count()
    completed_requests = blood_requests_table.objects.filter(request_status__icontains='completed').count()

    total_hospitals = hospitl_table.objects.count()
    approved_hospitals = hospitl_table.objects.filter(status='active').count()
    total_bloodbanks = blood_banks_table.objects.count()
    approved_bloodbanks = blood_banks_table.objects.filter(status='active').count()
    total_donors = donor_table.objects.count()
    eligible_donors = donor_table.objects.filter(eligibility_status__iexact='eligible').count()
    total_patients = patient_table.objects.count()
    active_facilities = approved_hospitals + approved_bloodbanks

    # Real-time blood group demand distribution (sorted by demand descending)
    blood_groups = ['B+', 'A+', 'AB+', 'O+', 'A-', 'B-', 'O-', 'AB-']
    bg_stats = []
    for bg in blood_groups:
        count = blood_requests_table.objects.filter(blood_group=bg).count()
        pct = round((count / total_requests) * 100, 1) if total_requests > 0 else 0
        bg_stats.append({
            'group': bg,
            'count': count,
            'percent': pct
        })
    bg_stats = sorted(bg_stats, key=lambda x: x['count'], reverse=True)

    # Real-time blood request status breakdown for pie chart
    status_mapping = [
        ('COMPLETED', 'Completed', '#10b981', '#ecfdf5'),
        ('TIMED OUT', 'Timed Out', '#f97316', '#fff7ed'),
        ('REJECTED', 'Rejected', '#ef4444', '#fef2f2'),
        ('PENDING', 'Pending', '#f59e0b', '#fffbeb'),
        ('APPROVED', 'Active', '#3b82f6', '#eff6ff'),
    ]
    status_stats = []
    for st_code, st_label, st_color, st_bg in status_mapping:
        count = blood_requests_table.objects.filter(request_status__iexact=st_code).count()
        if count > 0 or st_code in ['COMPLETED', 'TIMED OUT', 'PENDING', 'REJECTED']:
            pct = round((count / total_requests) * 100, 1) if total_requests > 0 else 0
            status_stats.append({
                'status': st_code,
                'label': st_label,
                'count': count,
                'percent': pct,
                'color': st_color,
                'bg': st_bg
            })

    import json
    context = {
        'active_tab': 'reports',
        'total_requests': total_requests,
        'completed_requests': completed_requests,
        'total_hospitals': total_hospitals,
        'approved_hospitals': approved_hospitals,
        'total_bloodbanks': total_bloodbanks,
        'approved_bloodbanks': approved_bloodbanks,
        'total_donors': total_donors,
        'eligible_donors': eligible_donors,
        'total_patients': total_patients,
        'active_facilities': active_facilities,
        'bg_stats': bg_stats,
        'status_stats': status_stats,
        'status_labels_json': json.dumps([s['label'] for s in status_stats]),
        'status_counts_json': json.dumps([s['count'] for s in status_stats]),
        'status_colors_json': json.dumps([s['color'] for s in status_stats]),
        **get_admin_counts()
    }
    return render(request, 'admin/admin_reports.html', context)


def admin_notifications(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    notifications = []
    for h in hospitl_table.objects.filter(status='pending').order_by('-id')[:5]:
        notifications.append({
            'type': 'warning',
            'icon': 'bi-hospital',
            'title': f"Hospital Verification Awaiting Approval: {h.hospital_name}",
            'message': f"License {h.license_number} submitted from {h.address}. Needs administrative review.",
            'time': 'Pending action',
            'link': '/myapp/admin_hospitals/',
            'link_text': 'Review Hospital'
        })

    for bb in blood_banks_table.objects.filter(status='pending').order_by('-id')[:10]:
        notifications.append({
            'type': 'info',
            'icon': 'bi-building',
            'title': f"New Blood Bank Facility Affiliation: {bb.blood_bank_name}",
            'message': f"Facility license {bb.license_number} registered in the system.",
            'time': 'Pending action',
            'link': '/myapp/admin_bloodbanks/',
            'link_text': 'Review Blood Bank'
        })

    context = {
        'active_tab': 'notifications',
        'notifications': notifications,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_notifications.html', context)


def admin_settings(request):
    if not is_admin_user(request.user):
        messages.error(request, "Access restricted to administrators.")
        return redirect('/myapp/loginpage/')

    admin_u = request.user
    ut = user_table.objects.filter(LOGIN=admin_u).first()
    admin_rec = admin_table.objects.filter(USER=ut).first() if ut else None

    if request.method == "POST":
        action = request.POST.get('action')
        if action == 'update_profile':
            name = request.POST.get('name', '').strip()
            email = request.POST.get('email', '').strip()
            phone = request.POST.get('phone', '').strip()
            designation = request.POST.get('designation', '').strip()

            admin_u.email = email
            admin_u.first_name = name
            admin_u.save()

            if ut:
                ut.name = name
                ut.email = email
                if phone.isdigit():
                    ut.phone = int(phone)
                ut.save()

            if admin_rec and designation:
                admin_rec.designation = designation
                admin_rec.save()

            messages.success(request, "Administrator profile updated successfully.")
            return redirect('/myapp/admin_settings/')

        elif action == 'change_password':
            curr_pass = request.POST.get('current_password', '')
            new_pass = request.POST.get('new_password', '')
            conf_pass = request.POST.get('confirm_password', '')

            if not admin_u.check_password(curr_pass):
                messages.error(request, "Current password is incorrect.")
            elif len(new_pass) < 6:
                messages.error(request, "New password must be at least 6 characters.")
            elif new_pass != conf_pass:
                messages.error(request, "New passwords do not match.")
            else:
                admin_u.set_password(new_pass)
                admin_u.save()
                update_session_auth_hash(request, admin_u)
                messages.success(request, "Admin password updated successfully.")
            return redirect('/myapp/admin_settings/')

    context = {
        'active_tab': 'settings',
        'admin_user': admin_u,
        'admin_user_table': ut,
        'admin_record': admin_rec,
        **get_admin_counts()
    }
    return render(request, 'admin/admin_settings.html', context)


def admin_logout(request):
    logout(request)
    messages.success(request, "You have been securely logged out.")
    return redirect('/myapp/loginpage/')


def verify_hospital(request):
    return admin_hospitals(request)


def verify_blood_bank(request):
    return admin_bloodbanks(request)


def api_admin_live_stats(request):
    if not is_admin_user(request.user):
        return JsonResponse({'error': 'Unauthorized'}, status=403)

    total_hospitals = hospitl_table.objects.count()
    pending_hospitals = hospitl_table.objects.filter(status='pending').count()
    approved_hospitals = hospitl_table.objects.filter(status='active').count()

    total_bloodbanks = blood_banks_table.objects.count()
    pending_bloodbanks = blood_banks_table.objects.filter(status='pending').count()
    approved_bloodbanks = blood_banks_table.objects.filter(status='active').count()

    total_donors = donor_table.objects.count()
    eligible_donors = donor_table.objects.filter(eligibility_status__iexact='eligible').count()

    total_requests = blood_requests_table.objects.count()
    pending_requests = blood_requests_table.objects.filter(request_status='pending').count()
    active_requests = blood_requests_table.objects.filter(request_status__in=['active', 'approved', 'DISPATCHED']).count()
    completed_requests = blood_requests_table.objects.filter(request_status__icontains='completed').count()
    emergency_count = blood_requests_table.objects.filter(emergency='yes').count()

    latest_hospital = hospitl_table.objects.filter(status='pending').order_by('-id').first()
    latest_hospital_data = {
        'id': latest_hospital.id,
        'name': latest_hospital.hospital_name,
        'license': latest_hospital.license_number,
        'address': latest_hospital.address,
        'phone': str(latest_hospital.phone),
        'contact': latest_hospital.contact_person
    } if latest_hospital else None

    latest_bloodbank = blood_banks_table.objects.filter(status='pending').order_by('-id').first()
    latest_bloodbank_data = {
        'id': latest_bloodbank.id,
        'name': latest_bloodbank.blood_bank_name,
        'license': latest_bloodbank.license_number,
        'address': latest_bloodbank.address,
        'phone': str(latest_bloodbank.phone),
        'contact': latest_bloodbank.contact_person
    } if latest_bloodbank else None

    latest_emergency = blood_requests_table.objects.filter(emergency='yes', request_status='pending').order_by('-id').first()
    latest_emergency_data = {
        'id': latest_emergency.id,
        'code': f"REQ{latest_emergency.id:04d}",
        'patient_name': latest_emergency.patient_name or (latest_emergency.PATIENT.name if latest_emergency.PATIENT else 'Emergency Patient'),
        'blood_group': latest_emergency.blood_group,
        'units': latest_emergency.units_required,
        'hospital': latest_emergency.HOSPITAL.hospital_name if latest_emergency.HOSPITAL else ''
    } if latest_emergency else None

    pending_facilities = []
    for h in hospitl_table.objects.filter(status='pending').order_by('-id')[:5]:
        pending_facilities.append({
            'id': h.id,
            'type': 'hospital',
            'type_label': 'Hospital',
            'name': h.hospital_name,
            'license': h.license_number,
            'phone': str(h.phone)
        })
    for bb in blood_banks_table.objects.filter(status='pending').order_by('-id')[:5]:
        pending_facilities.append({
            'id': bb.id,
            'type': 'bloodbank',
            'type_label': 'Blood Bank',
            'name': bb.blood_bank_name,
            'license': bb.license_number,
            'phone': str(bb.phone)
        })

    recent_requests_data = []
    for r in blood_requests_table.objects.order_by('-id')[:5]:
        p_name = r.patient_name or (r.PATIENT.name if r.PATIENT else 'Unknown')
        h_name = r.HOSPITAL.hospital_name if r.HOSPITAL else 'Facility'
        recent_requests_data.append({
            'id': r.id,
            'code': f"REQ{r.id:04d}",
            'patient_name': p_name,
            'hospital_name': h_name,
            'blood_group': r.blood_group,
            'units': r.units_required,
            'emergency': (r.emergency == 'yes'),
            'status': r.request_status
        })

    blood_groups = ['A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-']
    inventory_summary = []
    for bg in blood_groups:
        inv_records = blood_inventory_table.objects.filter(blood_group=bg)
        total_units = 0
        for inv in inv_records:
            try:
                total_units += int(float(inv.units_available))
            except Exception:
                pass
        inventory_summary.append({
            'group': bg,
            'units': total_units
        })

    # Live blood group demand distribution
    bg_stats = []
    for bg in ['B+', 'A+', 'AB+', 'O+', 'A-', 'B-', 'O-', 'AB-']:
        count = blood_requests_table.objects.filter(blood_group=bg).count()
        pct = round((count / total_requests) * 100, 1) if total_requests > 0 else 0
        bg_stats.append({
            'group': bg,
            'count': count,
            'percent': pct
        })
    bg_stats = sorted(bg_stats, key=lambda x: x['count'], reverse=True)

    # Live blood request status breakdown for pie chart
    status_mapping = [
        ('COMPLETED', 'Completed', '#10b981', '#ecfdf5'),
        ('TIMED OUT', 'Timed Out', '#f97316', '#fff7ed'),
        ('REJECTED', 'Rejected', '#ef4444', '#fef2f2'),
        ('PENDING', 'Pending', '#f59e0b', '#fffbeb'),
        ('APPROVED', 'Active', '#3b82f6', '#eff6ff'),
    ]
    status_stats = []
    for st_code, st_label, st_color, st_bg in status_mapping:
        count = blood_requests_table.objects.filter(request_status__iexact=st_code).count()
        if count > 0 or st_code in ['COMPLETED', 'TIMED OUT', 'PENDING', 'REJECTED']:
            pct = round((count / total_requests) * 100, 1) if total_requests > 0 else 0
            status_stats.append({
                'status': st_code,
                'label': st_label,
                'count': count,
                'percent': pct,
                'color': st_color,
                'bg': st_bg
            })

    return JsonResponse({
        'success': True,
        'total_hospitals': total_hospitals,
        'pending_hospitals': pending_hospitals,
        'approved_hospitals': approved_hospitals,
        'total_bloodbanks': total_bloodbanks,
        'pending_bloodbanks': pending_bloodbanks,
        'approved_bloodbanks': approved_bloodbanks,
        'total_donors': total_donors,
        'eligible_donors': eligible_donors,
        'total_requests': total_requests,
        'pending_requests': pending_requests,
        'active_requests': active_requests,
        'completed_requests': completed_requests,
        'emergency_count': emergency_count,
        'pending_facilities': pending_facilities,
        'recent_requests': recent_requests_data,
        'inventory_summary': inventory_summary,
        'bg_stats': bg_stats,
        'status_stats': status_stats,
        'latest_hospital': latest_hospital_data,
        'latest_bloodbank': latest_bloodbank_data,
        'latest_emergency': latest_emergency_data,
        'timestamp': timezone.now().strftime('%H:%M:%S')
    })



############################## API Endpoints ######################

def api_nearby_facilities(request):
    """
    JSON API endpoint returning nearby hospitals, blood banks, and compatible donors
    based on requested location and optional blood group.
    """
    location = request.GET.get('location', '').strip()
    blood_group = request.GET.get('blood_group', '').strip()
    
    if not location and request.user.is_authenticated:
        try:
            pt = patient_table.objects.get(LOGIN=request.user)
            location = pt.address or ''
            if not blood_group:
                blood_group = pt.blood_group or ''
        except Exception:
            try:
                dn = donor_table.objects.get(LOGIN=request.user)
                location = dn.address or ''
                if not blood_group:
                    blood_group = dn.blood_group or ''
            except Exception:
                pass
                
    if not location:
        location = 'Kozhikode, Kerala'
        
    nearest_hospitals = get_nearest_hospitals(location, limit=8)
    nearest_blood_banks = get_nearest_blood_banks(location, blood_group=blood_group, limit=8)
    nearest_donors = get_nearest_donors(location, blood_group=blood_group, limit=8)
    compatible_groups = get_compatible_donor_groups(blood_group) if blood_group else []

    hospitals_data = []
    for h in nearest_hospitals:
        hospitals_data.append({
            'id': h['id'],
            'name': h['hospital_name'],
            'address': h['address'],
            'phone': str(h['phone']),
            'email': h['email'],
            'has_blood_bank': h['has_blood_bank'],
            'distance_km': h['distance_km'],
            'distance_str': h['distance_str'],
        })

    blood_banks_data = []
    for bb in nearest_blood_banks:
        blood_banks_data.append({
            'id': bb['id'],
            'name': bb['blood_bank_name'],
            'address': bb['address'],
            'phone': str(bb['phone']),
            'email': bb['email'],
            'distance_km': bb['distance_km'],
            'distance_str': bb['distance_str'],
            'stock_units': bb['stock_units'],
            'stock_status': bb['stock_status'],
        })

    donors_data = []
    for d in nearest_donors:
        donors_data.append({
            'id': d['id'],
            'name': d['name'],
            'blood_group': d['blood_group'],
            'address': d['address'],
            'phone': str(d['phone']) if d['phone'] else '',
            'distance_km': d['distance_km'],
            'distance_str': d['distance_str'],
        })

    return JsonResponse({
        'success': True,
        'location': location,
        'blood_group': blood_group,
        'compatible_groups': compatible_groups,
        'hospitals': hospitals_data,
        'blood_banks': blood_banks_data,
        'donors': donors_data,
    })


##############################patient######################

def check_and_update_timeouts():
    try:
        timed_out_reqs = blood_requests_table.objects.filter(
            required_date__lt=datetime.date.today()
        ).exclude(
            request_status__in=['COMPLETED', 'REJECTED', 'TIMED OUT']
        )
        for req in timed_out_reqs:
            # Check for any active RESERVED allocations linked to this request
            active_allocs = blood_allocation_table.objects.filter(BLOOD_REQUEST=req, status='RESERVED')
            for alloc in active_allocs:
                # Restore units to blood bank inventory
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=alloc.BLOOD_BANK, blood_group=alloc.blood_group).first()
                if inv_item:
                    try:
                        avail = float(inv_item.units_available)
                    except (ValueError, TypeError):
                        avail = 0.0
                    inv_item.units_available = format_units(avail + alloc.units_allocated)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                alloc.status = 'RETURNED'
                alloc.notes = f"Automatically returned {alloc.units_allocated} unit(s) due to request timeout."
                alloc.save()
            req.request_status = 'TIMED OUT'
            req.save()
            transfusion_table.objects.filter(BLOOD_REQUEST=req).delete()
    except Exception:
        pass


def ensure_hospital_blood_bank(hospital_obj):
    if not hospital_obj or hospital_obj.has_blood_bank != 'yes':
        return None
    bb_profile, created = blood_banks_table.objects.get_or_create(
        LOGIN=hospital_obj.LOGIN,
        defaults={
            'blood_bank_name': f"{hospital_obj.hospital_name} Blood Bank",
            'license_number': hospital_obj.license_number or 'LIC-HOSP-BB',
            'address': hospital_obj.address or 'Kozhikode, Kerala',
            'contact_person': hospital_obj.contact_person or hospital_obj.hospital_name,
            'phone': hospital_obj.phone or 9876543210,
            'email': hospital_obj.email or (hospital_obj.LOGIN.email if hospital_obj.LOGIN else 'hospital_bb@test.com'),
            'status': hospital_obj.status or 'pending'
        }
    )
    # Ensure inventory items exist
    blood_groups = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
    for bg in blood_groups:
        blood_inventory_table.objects.get_or_create(
            BLOOD_BANK=bb_profile,
            blood_group=bg,
            defaults={
                'units_available': '0',
                'last_updated': timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
            }
        )
    return bb_profile


def ensure_all_hospital_bloodbanks():
    for hosp in hospitl_table.objects.filter(has_blood_bank='yes'):
        ensure_hospital_blood_bank(hosp)


def patient_home(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')
    
    check_and_update_timeouts()
    
    # Get profile
    patient_profile = None
    patient_age = None
    try:
        patient_profile = patient_table.objects.get(LOGIN=request.user)
        if patient_profile.dob:
            today = datetime.date.today()
            dob_date = patient_profile.dob
            patient_age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
    except patient_table.DoesNotExist:
        pass

    patient_loc = patient_profile.address if (patient_profile and patient_profile.address) else 'Kozhikode, Kerala'
    patient_bg = patient_profile.blood_group if patient_profile else None

    # Donation history and donor profile
    donations = []
    donor_profile = None
    try:
        donor_profile = donor_table.objects.get(LOGIN=request.user)
        donations = donation_history_table.objects.filter(DONOR=donor_profile).order_by('-donation_date')
    except Exception:
        pass

    next_eligible_date = None
    if donor_profile and donor_profile.last_donation_date:
        next_eligible_date = donor_profile.last_donation_date + datetime.timedelta(days=90)

    # Get patient's own requests (My Requests - UI format 16)
    my_requests = []
    latest_request_response = None
    accepted_responses = []
    accepted_count = 0
    if patient_profile:
        raw_requests = blood_requests_table.objects.filter(PATIENT=patient_profile).order_by('-id')
        for req in raw_requests:
            req.is_creator = True
            req.is_my_donation = False
            req_accepted = donor_response_table.objects.filter(BLOOD_REQUEST=req, response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']).order_by('-id')
            req.accepted_responses = list(req_accepted)
            req.accepted_count = req_accepted.count()
            req.latest_response = req_accepted.first()
            req.assigned_donor = req_accepted.filter(response_status='ASSIGNED').first()
            # Attach distance to hospital
            req_hosp_loc = req.HOSPITAL.address if req.HOSPITAL else ''
            req.distance_km = calculate_distance_km(patient_loc, req_hosp_loc)
            req.distance_str = format_distance_str(req.distance_km)
            # Blood bank allocations for this request (added line by line under donors)
            req_allocations = list(blood_allocation_table.objects.filter(
                BLOOD_REQUEST=req,
                status__in=['RESERVED', 'USED']
            ).select_related('BLOOD_BANK').order_by('id'))
            req.blood_bank_allocations = req_allocations
            req.blood_bank_allocations_count = len(req_allocations)
            req.blood_bank_units_count = sum(a.units_allocated for a in req_allocations)
            my_requests.append(req)
    user_donor = donor_profile
    if not user_donor and patient_profile:
        user_donor = donor_table.objects.filter(LOGIN=request.user).first()

    blood_bank_allocations = []
    if my_requests:
        accepted_responses = my_requests[0].accepted_responses
        accepted_count = my_requests[0].accepted_count
        latest_request_response = my_requests[0].latest_response
        blood_bank_allocations = my_requests[0].blood_bank_allocations

    # Get all verified and normal requests (Verified Requests - UI format 13)
    verified_requests = blood_requests_table.objects.filter(request_status__in=['APPROVED', 'PENDING']).order_by('-id')
    if patient_profile:
        verified_requests = verified_requests.filter(blood_group=patient_profile.blood_group).exclude(PATIENT=patient_profile)

    # Exclude requests that this user has already confirmed/accepted to donate for
    if user_donor:
        already_accepted_ids = donor_response_table.objects.filter(
            DONOR=user_donor,
            response_status__in=['ACCEPTED', 'ASSIGNED']
        ).values_list('BLOOD_REQUEST_id', flat=True)
        verified_requests = verified_requests.exclude(id__in=already_accepted_ids)
    
    # Rank verified requests by distance from patient location
    verified_requests = rank_blood_requests_by_distance(verified_requests, patient_loc)
    if donor_profile and donor_profile.last_donation_date:
        next_eligible_date = donor_profile.last_donation_date + datetime.timedelta(days=90)

    # Build dynamic notifications
    notifications = []
    
    # Fetch all approved emergency requests created by hospitals matching patient/donor blood group
    patient_bg = patient_profile.blood_group if (patient_profile and patient_profile.blood_group) else (donor_profile.blood_group if (donor_profile and donor_profile.blood_group) else None)
    hospital_emergencies = blood_requests_table.objects.filter(
        emergency='yes',
        request_status='APPROVED',
        PATIENT__LOGIN__username='hospital_emergency'
    ).order_by('-id')

    if patient_bg:
        hospital_emergencies = hospital_emergencies.filter(blood_group__iexact=patient_bg.strip())
    else:
        hospital_emergencies = hospital_emergencies.none()

    if user_donor:
        already_responded_ids = donor_response_table.objects.filter(
            DONOR=user_donor,
            response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']
        ).values_list('BLOOD_REQUEST_id', flat=True)
        hospital_emergencies = hospital_emergencies.exclude(id__in=already_responded_ids)

    for req in hospital_emergencies:
        notifications.append({
            'title': '🚨 Hospital Emergency Request',
            'message': f"Emergency: {req.blood_group} blood ({req.units_required} units) required at {req.HOSPITAL.hospital_name}.",
            'time': f"Published on {req.created_at}",
            'icon': 'bi-exclamation-triangle-fill',
            'class': 'bg-red-light',
            'is_emergency': True
        })
    
    # 1. Patient's own requests notifications
    for req in my_requests:
        if req.request_status == 'PENDING':
            notifications.append({
                'title': 'Request Verification Pending',
                'message': f"Your request for {req.blood_group} ({req.units_required}) at {req.HOSPITAL.hospital_name} is registered and pending verification.",
                'time': f"Submitted on {req.created_at}",
                'icon': 'bi-clock-history',
                'class': 'bg-blue-light'
            })
        elif req.request_status == 'APPROVED':
            notifications.append({
                'title': 'Request Verified & Published',
                'message': f"Your request for {req.blood_group} ({req.units_required}) has been verified and published to active donors.",
                'time': f"Approved",
                'icon': 'bi-check-circle-fill',
                'class': 'bg-green-light'
            })
        elif req.request_status == 'REJECTED':
            notifications.append({
                'title': 'Request Rejected',
                'message': f"Your request for {req.blood_group} has been rejected by the hospital.",
                'time': f"Processed",
                'icon': 'bi-x-circle-fill',
                'class': 'bg-red-light'
            })

    # 2. General notifications (matched blood requests from others)
    if patient_profile:
        matched_reqs = blood_requests_table.objects.filter(
            request_status='APPROVED',
            blood_group=patient_profile.blood_group
        ).exclude(PATIENT=patient_profile).order_by('-id')[:5]
        
        for req in matched_reqs:
            notifications.append({
                'title': 'Urgent Blood Requirement Matched',
                'message': f"An urgent request for blood group {req.blood_group} ({req.units_required}) is available for donation at {req.HOSPITAL.hospital_name}.",
                'time': f"Published on {req.created_at}",
                'icon': 'bi-droplet-fill',
                'class': 'bg-red-light'
            })

    # 3. Donation completion notifications (when donations are recorded)
    for donation in donations[:5]:
        facility_name = donation.BLOOD_BANK.blood_bank_name if donation.BLOOD_BANK else (donation.HOSPITAL.hospital_name if donation.HOSPITAL else (donation.BLOOD_REQUEST.HOSPITAL.hospital_name if donation.BLOOD_REQUEST and donation.BLOOD_REQUEST.HOSPITAL else 'Medical Center'))
        req_ref = f" for Blood Request REQ{donation.BLOOD_REQUEST.id:04d}" if donation.BLOOD_REQUEST else ""
        notifications.append({
            'title': '🩸 Blood Donation Recorded (Donated)',
            'message': f"Thank you for your generous donation! Your blood donation of {donation.display_units} of {donation.blood_group}{req_ref} at {facility_name} has been confirmed. Transfusion records are recorded and your total donation count has been incremented.",
            'time': f"Donated on {donation.donation_date}",
            'icon': 'bi-check-circle-fill',
            'class': 'bg-green-light'
        })

    # Check if this user has any active blood requests that are not completed/rejected/timed out
    has_active_request = False
    if patient_profile:
        has_active_request = blood_requests_table.objects.filter(
            PATIENT=patient_profile
        ).exclude(request_status__in=['COMPLETED', 'REJECTED', 'TIMED OUT']).exists()

    # Determine donation eligibility and appointment restriction using unified rules
    user_tab = patient_profile.USER if patient_profile else (donor_profile.USER if donor_profile else None)
    is_eligible, ineligible_reason, next_elig_dt, days_rem = get_user_eligibility(request.user, user_tab)
    next_eligible_date = next_elig_dt.strftime('%Y-%m-%d') if next_elig_dt else None
    if donor_profile:
        expected_status = 'eligible' if is_eligible else 'ineligible'
        if donor_profile.eligibility_status != expected_status:
            donor_profile.eligibility_status = expected_status
            donor_profile.save(update_fields=['eligibility_status'])

    can_apply_appointment = True
    appointment_blocked_reason = ""
    if has_active_request:
        can_apply_appointment = False
        appointment_blocked_reason = "You cannot apply for appointments while you have an active blood request."
    elif not is_eligible:
        can_apply_appointment = False
        appointment_blocked_reason = ineligible_reason or "You are currently not eligible to apply for donation appointments."

    hospitals = hospitl_table.objects.all()
    nearest_hospitals = get_nearest_hospitals(patient_loc, limit=6)
    nearest_bloodbanks = get_nearest_blood_banks(patient_loc, blood_group=patient_bg, limit=6)
    ensure_all_hospital_bloodbanks()
    all_bloodbanks = blood_banks_table.objects.all().order_by('blood_bank_name')

    user_prof = patient_profile.USER if patient_profile else user_table.objects.filter(LOGIN=request.user).first()
    my_appointments = []
    if user_prof:
        my_appointments = appointment_table.objects.filter(USER=user_prof).order_by('-appointment_date', '-id')
    today_date = datetime.date.today().strftime('%Y-%m-%d')

    context = {
        'profile': patient_profile,
        'user_table': patient_profile.USER if patient_profile else None,
        'patient_age': patient_age,
        'role': 'patient',
        'my_requests': my_requests,
        'verified_requests': verified_requests,
        'donations': donations,
        'donor_profile': donor_profile,
        'notifications': notifications,
        'latest_request_response': latest_request_response,
        'next_eligible_date': next_eligible_date,
        'accepted_responses': accepted_responses,
        'accepted_count': accepted_count,
        'blood_bank_allocations': blood_bank_allocations,
        'has_active_request': has_active_request,
        'is_eligible': is_eligible,
        'ineligible_reason': ineligible_reason,
        'next_eligible_date': next_eligible_date,
        'can_apply_appointment': can_apply_appointment,
        'appointment_blocked_reason': appointment_blocked_reason,
        'all_bloodbanks': all_bloodbanks,
        'my_appointments': my_appointments,
        'today_date': today_date,
        'latest_emergency': hospital_emergencies.first(),
        'hospitals': hospitals,
        'nearest_hospitals': nearest_hospitals,
        'nearest_bloodbanks': nearest_bloodbanks,
        'user_location': patient_loc,
    }
    return render(request,'patient/patient_home.html', context)

def patient_registration(request):
    hospitals = hospitl_table.objects.filter(status='active')

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        dob = request.POST.get('dob')
        gender = request.POST.get('gender')
        blood_group = request.POST.get('blood_group')
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        address = request.POST.get('address', '').strip()
        hospital_id = request.POST.get('hospital')
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        # Validation
        if not username:
            messages.error(request, "Username is required!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        if password != confirm_password:
            messages.error(request, "Passwords do not match!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "Username is already taken!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email is already registered!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        # Email format validation
        if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            messages.error(request, "Please enter a valid email address!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        # Phone number validation (exactly 10 digits)
        if not re.match(r'^\d{10}$', phone):
            messages.error(request, "Phone number must be exactly 10 digits!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        # Date of birth validation (above 18 and max 150)
        if dob:
            try:
                dob_date = datetime.datetime.strptime(dob, "%Y-%m-%d").date()
                today = datetime.date.today()
                age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
                if age < 18:
                    messages.error(request, "You must be at least 18 years old to register.")
                    return render(request, 'patient/registration.html', {'hospitals': hospitals})
                if age > 150:
                    messages.error(request, "Age must be at most 150 years old.")
                    return render(request, 'patient/registration.html', {'hospitals': hospitals})
            except ValueError:
                messages.error(request, "Invalid Date of Birth format!")
                return render(request, 'patient/registration.html', {'hospitals': hospitals})
        else:
            messages.error(request, "Date of Birth is required!")
            return render(request, 'patient/registration.html', {'hospitals': hospitals})

        hospital_obj = None
        if hospital_id:
            try:
                hospital_obj = hospitl_table.objects.get(id=hospital_id)
            except (hospitl_table.DoesNotExist, ValueError):
                messages.error(request, "Selected hospital does not exist!")
                return render(request, 'patient/registration.html', {'hospitals': hospitals})

        # Create Django User
        user = User.objects.create_user(username=username, password=password, email=email)
        
        # Add User to patient Group
        group, _ = Group.objects.get_or_create(name='patient')
        user.groups.add(group)

        # Create user_table Profile
        u_tab = user_table.objects.create(
            LOGIN=user,
            name=full_name,
            email=email,
            phone=phone,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )

        # Create patient_table entry
        patient_table.objects.create(
            LOGIN=user,
            USER=u_tab,
            HOSPITAL=hospital_obj,
            name=full_name,
            dob=dob_date,
            blood_group=blood_group,
            address=address
        )

        messages.success(request, "Registration successful! Please login.")
        return redirect('/myapp/loginpage/')

    return render(request, 'patient/registration.html', {'hospitals': hospitals})

def patient_blood_request(request):
    hospitals = hospitl_table.objects.all()
    patient_profile = None
    patient_age = None
    if request.user.is_authenticated:
        try:
            patient_profile = patient_table.objects.get(LOGIN=request.user)
            if patient_profile.dob:
                today = datetime.date.today()
                dob_date = patient_profile.dob
                patient_age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
        except patient_table.DoesNotExist:
            # Check if they are a donor
            try:
                donor_profile = donor_table.objects.get(LOGIN=request.user)
                class TempPatientProfile:
                    def __init__(self, donor):
                        self.name = donor.USER.name
                        self.dob = donor.dob
                        self.blood_group = donor.blood_group
                        self.address = donor.address
                        self.USER = donor.USER
                patient_profile = TempPatientProfile(donor_profile)
                if patient_profile.dob:
                    dob_val = patient_profile.dob
                    if isinstance(dob_val, str):
                        try:
                            dob_date = datetime.datetime.strptime(dob_val, "%Y-%m-%d").date()
                        except ValueError:
                            dob_date = None
                    else:
                        dob_date = dob_val
                    
                    if dob_date:
                        today = datetime.date.today()
                        patient_age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
            except donor_table.DoesNotExist:
                pass

    patient_loc = 'Kozhikode, Kerala'
    patient_bg = None
    if patient_profile:
        if hasattr(patient_profile, 'address') and patient_profile.address:
            patient_loc = patient_profile.address
        if hasattr(patient_profile, 'blood_group') and patient_profile.blood_group:
            patient_bg = patient_profile.blood_group

    if request.method == 'POST':
        if not request.user.is_authenticated:
            messages.error(request, "Please login to submit a request.")
            return redirect('/myapp/loginpage/')
            
        patient_name = request.POST.get('patient_name')
        age = request.POST.get('age')
        blood_group = request.POST.get('blood_group')
        units_required = request.POST.get('units_required')
        hospital_id = request.POST.get('hospital')
        location = request.POST.get('location')
        required_date_str = request.POST.get('required_date')
        description = request.POST.get('description')
        document = request.FILES.get('document')

        # Form Validation
        if not (patient_name and age and blood_group and units_required and location and required_date_str and description):
            messages.error(request, "All fields are required!")
            return render(request, 'patient/blood_request.html', {
                'hospitals': hospitals,
                'patient_profile': patient_profile,
                'patient_age': patient_age,
                'patient_location': patient_loc,
            })

        # Age validation
        try:
            age_int = int(age)
            if age_int <= 0 or age_int > 150:
                messages.error(request, "Please enter a valid age (1-150)!")
                return render(request, 'patient/blood_request.html', {
                    'hospitals': hospitals,
                    'patient_profile': patient_profile,
                    'patient_age': patient_age,
                    'patient_location': patient_loc,
                })
        except ValueError:
            messages.error(request, "Age must be a valid number!")
            return render(request, 'patient/blood_request.html', {
                'hospitals': hospitals,
                'patient_profile': patient_profile,
                'patient_age': patient_age,
                'patient_location': patient_loc,
            })

        # Required Date validation (must not be in the past)
        try:
            req_date = datetime.datetime.strptime(required_date_str, "%Y-%m-%d").date()
            if req_date < datetime.date.today():
                messages.error(request, "Required date cannot be in the past!")
                return render(request, 'patient/blood_request.html', {
                    'hospitals': hospitals,
                    'patient_profile': patient_profile,
                    'patient_age': patient_age,
                    'patient_location': patient_loc,
                })
        except ValueError:
            messages.error(request, "Invalid required date format!")
            return render(request, 'patient/blood_request.html', {
                'hospitals': hospitals,
                'patient_profile': patient_profile,
                'patient_age': patient_age,
                'patient_location': patient_loc,
            })

        # Hospital resolution
        hospital_obj = None
        if hospital_id:
            try:
                hospital_obj = hospitl_table.objects.get(id=hospital_id)
            except (hospitl_table.DoesNotExist, ValueError):
                pass
        if not hospital_obj:
            hospital_obj = hospitl_table.objects.first()

        if not hospital_obj:
            messages.error(request, "No hospital is currently available in the system.")
            return render(request, 'patient/blood_request.html', {
                'hospitals': hospitals,
                'patient_profile': patient_profile,
                'patient_age': patient_age,
                'patient_location': patient_loc,
            })

        # Optional Document validation
        if document:
            if document.size > 5 * 1024 * 1024:
                messages.error(request, "File size must not exceed 5 MB!")
                return render(request, 'patient/blood_request.html', {
                    'hospitals': hospitals,
                    'patient_profile': patient_profile,
                    'patient_age': patient_age,
                    'patient_location': patient_loc,
                })
            
            import os
            ext = os.path.splitext(document.name)[1].lower()
            if ext not in ['.jpg', '.jpeg', '.png', '.pdf']:
                messages.error(request, "Supported file formats are JPG, PNG, or PDF!")
                return render(request, 'patient/blood_request.html', {
                    'hospitals': hospitals,
                    'patient_profile': patient_profile,
                    'patient_age': patient_age,
                    'patient_location': patient_loc,
                })

        # Get patient profile
        try:
            p_profile = patient_table.objects.get(LOGIN=request.user)
            # Ensure name, blood group, address match if updated
            if p_profile.name != patient_name and patient_name:
                p_profile.name = patient_name
            if blood_group:
                p_profile.blood_group = blood_group
            if location:
                p_profile.address = location
            p_profile.save()
            patient_profile = p_profile
        except patient_table.DoesNotExist:
            # If not a patient, check if they are a donor
            try:
                donor_profile = donor_table.objects.get(LOGIN=request.user)
                # Create patient profile for them
                patient_profile = patient_table.objects.create(
                    LOGIN=request.user,
                    USER=donor_profile.USER,
                    HOSPITAL=hospital_obj,
                    name=donor_profile.USER.name or patient_name,
                    dob=donor_profile.dob,
                    blood_group=blood_group or donor_profile.blood_group,
                    address=location or donor_profile.address
                )
                # Add to patient group
                group, _ = Group.objects.get_or_create(name='patient')
                request.user.groups.add(group)
            except donor_table.DoesNotExist:
                messages.error(request, "Only registered patients or donors can raise blood requests.")
                return render(request, 'patient/blood_request.html', {
                    'hospitals': hospitals,
                    'patient_profile': patient_profile,
                    'patient_age': patient_age,
                    'patient_location': patient_loc,
                })

        # Save to database
        blood_requests_table.objects.create(
            PATIENT=patient_profile,
            HOSPITAL=hospital_obj,
            blood_group=blood_group,
            units_required=units_required,
            location=location,
            description=description,
            request_status='PENDING',
            emergency='no',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            verified_at='',
            patient_name=patient_name,
            age=age_int,
            required_date=req_date,
            document=document
        )

        # Automatically register patient as a donor if not already exists, or sync profile
        if not donor_table.objects.filter(LOGIN=request.user).exists():
            donor_table.objects.create(
                LOGIN=request.user,
                USER=patient_profile.USER,
                dob=patient_profile.dob if patient_profile.dob else datetime.date(2000, 1, 1),
                blood_group=patient_profile.blood_group,
                address=patient_profile.address,
                eligibility_status='eligible'
            )
            # Add User to donor Group
            group, _ = Group.objects.get_or_create(name='donor')
            request.user.groups.add(group)
        else:
            # Sync donor blood group and address if newly specified
            donor_obj = donor_table.objects.get(LOGIN=request.user)
            if blood_group and not donor_obj.blood_group:
                donor_obj.blood_group = blood_group
                donor_obj.save()

        messages.success(request, "Blood request submitted successfully!")
        try:
            u_profile = user_table.objects.get(LOGIN=request.user)
            if u_profile.role == 'donor':
                return redirect('/myapp/donor_home/')
        except Exception:
            pass
        return redirect('/myapp/patient_home/')

    return render(request, 'patient/blood_request.html', {
        'hospitals': hospitals,
        'patient_profile': patient_profile,
        'patient_age': patient_age,
        'patient_location': patient_loc,
    })

def patient_upload_docement(request):
    return render(request,'patient/upload_document.html')
###########################donor###################

def donor_home(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')
        
    check_and_update_timeouts()

    # Get donor profile
    donor_profile = None
    try:
        donor_profile = donor_table.objects.get(LOGIN=request.user)
    except donor_table.DoesNotExist:
        pass

    if donor_profile and ((donor_profile.USER and donor_profile.USER.status == 'disabled') or not request.user.is_active):
        messages.error(request, "Your donor account has been disabled by the administrator.")
        logout(request)
        return redirect('/myapp/loginpage/')

    donor_loc = donor_profile.address if (donor_profile and donor_profile.address) else 'Kozhikode, Kerala'
    donor_bg = donor_profile.blood_group if donor_profile else None

    # Get patient profile (if any) and own requests
    my_requests = []
    patient_profile = None
    patient_age = None
    latest_request_response = None
    accepted_responses = []
    accepted_count = 0
    try:
        patient_profile = patient_table.objects.filter(LOGIN=request.user).first()
        if patient_profile:
            raw_requests = blood_requests_table.objects.filter(PATIENT=patient_profile).order_by('-id')
            for req in raw_requests:
                req.is_creator = True
                req.is_my_donation = False
                req_accepted = donor_response_table.objects.filter(BLOOD_REQUEST=req, response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']).order_by('-id')
                req.accepted_responses = list(req_accepted)
                req.accepted_count = req_accepted.count()
                req.latest_response = req_accepted.first()
                req.assigned_donor = req_accepted.filter(response_status='ASSIGNED').first()
                req_hosp_loc = req.HOSPITAL.address if req.HOSPITAL else ''
                req.distance_km = calculate_distance_km(donor_loc, req_hosp_loc)
                req.distance_str = format_distance_str(req.distance_km)
                # Blood bank allocations for this request (added line by line under donors)
                req_allocations = list(blood_allocation_table.objects.filter(
                    BLOOD_REQUEST=req,
                    status__in=['RESERVED', 'USED']
                ).select_related('BLOOD_BANK').order_by('id'))
                req.blood_bank_allocations = req_allocations
                req.blood_bank_allocations_count = len(req_allocations)
                req.blood_bank_units_count = sum(a.units_allocated for a in req_allocations)
                my_requests.append(req)
            if patient_profile.dob:
                today = datetime.date.today()
                dob_date = patient_profile.dob
                patient_age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
    except Exception:
        pass


    latest_approved_request = None
    blood_bank_allocations = []
    if my_requests:
        accepted_responses = my_requests[0].accepted_responses
        accepted_count = my_requests[0].accepted_count
        latest_request_response = my_requests[0].latest_response
        blood_bank_allocations = my_requests[0].blood_bank_allocations
        for req in my_requests:
            if str(req.request_status).upper() in ['APPROVED', 'COMPLETED', 'ACTIVE', 'PUBLISHED', 'DISPATCHED']:
                latest_approved_request = req
                break

    # Get all verified and normal requests (Verified Requests - UI format 13)
    verified_requests = blood_requests_table.objects.filter(request_status__in=['APPROVED', 'PENDING']).order_by('-id')
    if donor_profile:
        verified_requests = verified_requests.filter(blood_group=donor_profile.blood_group)
    if patient_profile:
        verified_requests = verified_requests.exclude(PATIENT=patient_profile)

    # Exclude requests that this donor has already confirmed/accepted to donate for
    if donor_profile:
        already_accepted_ids = donor_response_table.objects.filter(
            DONOR=donor_profile,
            response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']
        ).values_list('BLOOD_REQUEST_id', flat=True)
        verified_requests = verified_requests.exclude(id__in=already_accepted_ids)

    # Rank verified requests by distance from donor location
    verified_requests = rank_blood_requests_by_distance(verified_requests, donor_loc)

    # Donation history
    donations = []
    if donor_profile:
        donations = donation_history_table.objects.filter(DONOR=donor_profile).order_by('-donation_date')

    next_eligible_date = None
    if donor_profile and donor_profile.last_donation_date:
        next_eligible_date = donor_profile.last_donation_date + datetime.timedelta(days=90)

    # Build dynamic notifications
    notifications = []
    
    # Fetch all approved emergency requests created by hospitals matching donor/patient blood group
    donor_bg = donor_profile.blood_group if (donor_profile and donor_profile.blood_group) else (patient_profile.blood_group if (patient_profile and patient_profile.blood_group) else None)
    hospital_emergencies = blood_requests_table.objects.filter(
        emergency='yes',
        request_status='APPROVED',
        PATIENT__LOGIN__username='hospital_emergency'
    ).order_by('-id')

    if donor_bg:
        hospital_emergencies = hospital_emergencies.filter(blood_group__iexact=donor_bg.strip())
    else:
        hospital_emergencies = hospital_emergencies.none()

    if donor_profile:
        already_responded_ids = donor_response_table.objects.filter(
            DONOR=donor_profile,
            response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']
        ).values_list('BLOOD_REQUEST_id', flat=True)
        hospital_emergencies = hospital_emergencies.exclude(id__in=already_responded_ids)

    for req in hospital_emergencies:
        req_date_str = f" (Required by: {req.required_date})" if req.required_date else ""
        notifications.append({
            'title': '🚨 Hospital Emergency Request',
            'message': f"Emergency: {req.blood_group} blood ({req.units_required} units) required at {req.HOSPITAL.hospital_name}{req_date_str}.",
            'time': f"Published on {req.created_at}",
            'icon': 'bi-exclamation-triangle-fill',
            'class': 'bg-red-light',
            'is_emergency': True
        })
    
    # 1. Active blood requests from others (matching blood group in city/district)
    matched_query = blood_requests_table.objects.filter(request_status='APPROVED')
    if donor_profile:
        matched_query = matched_query.filter(blood_group=donor_profile.blood_group)
    if patient_profile:
        matched_query = matched_query.exclude(PATIENT=patient_profile)
        
    for req in matched_query.order_by('-id')[:5]:
        req_date_str = f" (Required by: {req.required_date})" if req.required_date else ""
        notifications.append({
            'title': 'Urgent Blood Requirement Matched',
            'message': f"An urgent request for blood group {req.blood_group} ({req.units_required}) has been submitted at {req.HOSPITAL.hospital_name}{req_date_str}.",
            'time': f"Published on {req.created_at}",
            'icon': 'bi-droplet-fill',
            'class': 'bg-red-light'
        })

    # 2. General notifications (donation completions)
    for donation in donations[:5]:
        facility_name = donation.BLOOD_BANK.blood_bank_name if donation.BLOOD_BANK else (donation.HOSPITAL.hospital_name if donation.HOSPITAL else (donation.BLOOD_REQUEST.HOSPITAL.hospital_name if donation.BLOOD_REQUEST and donation.BLOOD_REQUEST.HOSPITAL else 'Medical Center'))
        req_ref = f" for Blood Request REQ{donation.BLOOD_REQUEST.id:04d}" if donation.BLOOD_REQUEST else ""
        notifications.append({
            'title': '🩸 Blood Donation Recorded (Donated)',
            'message': f"Thank you for your generous donation! Your blood donation of {donation.display_units} of {donation.blood_group}{req_ref} at {facility_name} has been confirmed. Transfusion records are recorded and your total donation count has been incremented.",
            'time': f"Donated on {donation.donation_date}",
            'icon': 'bi-check-circle-fill',
            'class': 'bg-green-light'
        })

    # Check if this user has any active blood requests that are not completed/rejected/timed out
    has_active_request = False
    if patient_profile:
        has_active_request = blood_requests_table.objects.filter(
            PATIENT=patient_profile
        ).exclude(request_status__in=['COMPLETED', 'REJECTED', 'TIMED OUT']).exists()

    # Determine donation eligibility and appointment restriction using unified rules
    is_eligible, ineligible_reason, next_eligible_date, days_rem = get_user_eligibility(request.user, donor_profile.USER if donor_profile else None)
    if donor_profile:
        expected_status = 'eligible' if is_eligible else 'ineligible'
        if donor_profile.eligibility_status != expected_status:
            donor_profile.eligibility_status = expected_status
            donor_profile.save(update_fields=['eligibility_status'])

    can_apply_appointment = True
    appointment_blocked_reason = ""
    if has_active_request:
        can_apply_appointment = False
        appointment_blocked_reason = "You cannot apply for appointments while you have an active blood request."
    elif not is_eligible:
        can_apply_appointment = False
        appointment_blocked_reason = ineligible_reason or "You are currently not eligible to apply for donation appointments."

    hospitals = hospitl_table.objects.all()
    nearest_hospitals = get_nearest_hospitals(donor_loc, limit=6)
    nearest_bloodbanks = get_nearest_blood_banks(donor_loc, blood_group=donor_bg, limit=6)
    ensure_all_hospital_bloodbanks()
    all_bloodbanks = blood_banks_table.objects.all().order_by('blood_bank_name')
    my_appointments = []
    if donor_profile and donor_profile.USER:
        my_appointments = appointment_table.objects.filter(USER=donor_profile.USER).order_by('-appointment_date', '-id')
    today_date = datetime.date.today().strftime('%Y-%m-%d')

    context = {
        'profile': donor_profile,
        'user_table': donor_profile.USER if donor_profile else None,
        'role': 'donor',
        'my_requests': my_requests,
        'verified_requests': verified_requests,
        'donations': donations,
        'donor_profile': donor_profile,
        'patient_profile': patient_profile,
        'patient_age': patient_age,
        'notifications': notifications,
        'latest_request_response': latest_request_response,
        'next_eligible_date': next_eligible_date,
        'accepted_responses': accepted_responses,
        'accepted_count': accepted_count,
        'blood_bank_allocations': blood_bank_allocations,
        'has_active_request': has_active_request,
        'is_eligible': is_eligible,
        'ineligible_reason': ineligible_reason,
        'can_apply_appointment': can_apply_appointment,
        'appointment_blocked_reason': appointment_blocked_reason,
        'latest_emergency': hospital_emergencies.first(),
        'hospitals': hospitals,
        'nearest_hospitals': nearest_hospitals,
        'nearest_bloodbanks': nearest_bloodbanks,
        'all_bloodbanks': all_bloodbanks,
        'my_appointments': my_appointments,
        'today_date': today_date,
        'user_location': donor_loc,
        'latest_approved_request': latest_approved_request,
    }
    return render(request,'donor/donor_home.html', context)


def request_appointment(request):
    if not request.user.is_authenticated:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
            return JsonResponse({'status': 'error', 'message': 'Please login to request an appointment.'}, status=401)
        return redirect('/myapp/loginpage/')

    # Determine redirect URL based on referer and user role
    referer = request.META.get('HTTP_REFERER', '')
    user_profile = user_table.objects.filter(LOGIN=request.user).first()
    if not user_profile:
        pat_prof = patient_table.objects.filter(LOGIN=request.user).first()
        if pat_prof:
            user_profile = pat_prof.USER
        else:
            donor_prof = donor_table.objects.filter(LOGIN=request.user).first()
            if donor_prof:
                user_profile = donor_prof.USER

    is_patient_context = ('patient_home' in referer) or (user_profile and user_profile.role == 'patient' and 'donor_home' not in referer)
    redirect_url = '/myapp/patient_home/?tab=appointments' if is_patient_context else '/myapp/donor_home/?tab=appointments'

    if request.method == 'POST':
        # 1. Active blood request restriction (person/self cannot apply if active blood request exists)
        patient_profiles = patient_table.objects.filter(LOGIN=request.user)
        if not patient_profiles.exists() and user_profile:
            patient_profiles = patient_table.objects.filter(USER=user_profile)

        has_active_request = False
        if patient_profiles.exists():
            has_active_request = blood_requests_table.objects.filter(
                PATIENT__in=patient_profiles
            ).exclude(request_status__in=['COMPLETED', 'REJECTED', 'TIMED OUT']).exists()

        if has_active_request:
            msg = 'You cannot apply for appointments while you have an active blood request.'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect(redirect_url)

        # 2. Eligibility restriction (cannot apply if not eligible)
        donor_prof = donor_table.objects.filter(LOGIN=request.user).first()
        if not donor_prof and user_profile:
            donor_prof = donor_table.objects.filter(USER=user_profile).first()

        is_eligible, ineligible_reason, next_elig_dt, days_rem = get_user_eligibility(request.user, user_profile)
        if not is_eligible:
            msg = f'You are not eligible to apply for donation appointments. {ineligible_reason}'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect(redirect_url)
        elif donor_prof and donor_prof.eligibility_status != 'eligible':
            donor_prof.eligibility_status = 'eligible'
            donor_prof.save(update_fields=['eligibility_status'])

        blood_bank_id = request.POST.get('blood_bank_id')
        appointment_date = request.POST.get('appointment_date')
        time_slot = request.POST.get('time_slot')
        notes = request.POST.get('notes', '').strip()
        purpose = request.POST.get('purpose', 'Voluntary Blood Donation').strip() or 'Voluntary Blood Donation'

        if not blood_bank_id or not appointment_date or not time_slot:
            msg = 'Please fill in all required fields (Blood Bank, Date, and Time Slot).'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect(redirect_url)

        # Check date not in past
        today_str = datetime.date.today().strftime('%Y-%m-%d')
        if str(appointment_date) < today_str:
            msg = 'Appointment date cannot be in the past.'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect(redirect_url)

        if not user_profile:
            msg = 'User profile not found. Please contact support.'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect(redirect_url)

        ensure_all_hospital_bloodbanks()
        try:
            blood_bank = blood_banks_table.objects.get(id=blood_bank_id)
        except blood_banks_table.DoesNotExist:
            msg = 'Selected blood bank not found.'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': msg}, status=404)
            messages.error(request, msg)
            return redirect(redirect_url)

        appt = appointment_table.objects.create(
            USER=user_profile,
            BLOOD_BANK=blood_bank,
            appointment_date=appointment_date,
            time_slot=time_slot,
            purpose=purpose,
            notes=notes,
            status='PENDING'
        )

        success_msg = 'You will be notified after the blood bank confirms this.'
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
            return JsonResponse({
                'status': 'success',
                'message': success_msg,
                'appointment_id': appt.id,
                'blood_bank': blood_bank.blood_bank_name,
                'date': str(appt.appointment_date),
                'slot': appt.time_slot,
                'redirect_url': redirect_url
            })

        messages.success(request, success_msg)
        return redirect(redirect_url)

    return redirect(redirect_url)


def cancel_appointment(request, appointment_id):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    referer = request.META.get('HTTP_REFERER', '')
    user_profile = user_table.objects.filter(LOGIN=request.user).first()
    if not user_profile:
        pat_prof = patient_table.objects.filter(LOGIN=request.user).first()
        if pat_prof:
            user_profile = pat_prof.USER
        else:
            donor_prof = donor_table.objects.filter(LOGIN=request.user).first()
            if donor_prof:
                user_profile = donor_prof.USER

    redirect_url = '/myapp/patient_home/?tab=appointments' if ('patient_home' in referer or (user_profile and user_profile.role == 'patient' and 'donor_home' not in referer)) else '/myapp/donor_home/?tab=appointments'

    try:
        appt = appointment_table.objects.get(id=appointment_id, USER=user_profile)
        if appt.status in ['PENDING', 'APPROVED']:
            appt.status = 'CANCELLED'
            appt.save()
            messages.success(request, 'Appointment cancelled successfully.')
        else:
            messages.info(request, f'Appointment is already {appt.status.lower()}.')
    except Exception as e:
        messages.error(request, f'Failed to cancel appointment: {str(e)}')

    return redirect(redirect_url)


def donor_registration(request):
    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        dob = request.POST.get('dob')
        blood_group = request.POST.get('blood_group')
        gender = request.POST.get('gender')
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        address = request.POST.get('address', '').strip()
        last_donation_str = request.POST.get('last_donation')
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        # Validation
        if not username:
            messages.error(request, "Username is required!")
            return render(request, 'donor/registration.html')

        if password != confirm_password:
            messages.error(request, "Passwords do not match!")
            return render(request, 'donor/registration.html')

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "Username is already taken!")
            return render(request, 'donor/registration.html')

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email is already registered!")
            return render(request, 'donor/registration.html')

        # Email format validation
        if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            messages.error(request, "Please enter a valid email address!")
            return render(request, 'donor/registration.html')

        # Phone number validation (exactly 10 digits)
        if not re.match(r'^\d{10}$', phone):
            messages.error(request, "Phone number must be exactly 10 digits!")
            return render(request, 'donor/registration.html')

        # Date of birth validation (above 18 and max 150)
        if dob:
            try:
                dob_date = datetime.datetime.strptime(dob, "%Y-%m-%d").date()
                today = datetime.date.today()
                age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
                if age < 18:
                    messages.error(request, "You must be at least 18 years old to register as a donor.")
                    return render(request, 'donor/registration.html')
                if age > 150:
                    messages.error(request, "Age must be at most 150 years old.")
                    return render(request, 'donor/registration.html')
            except ValueError:
                messages.error(request, "Invalid Date of Birth format!")
                return render(request, 'donor/registration.html')
        else:
            messages.error(request, "Date of Birth is required!")
            return render(request, 'donor/registration.html')

        # Last donation date validation
        last_donation_date = None
        eligibility = 'eligible'
        if last_donation_str:
            try:
                last_donation_date = datetime.datetime.strptime(last_donation_str, "%Y-%m-%d").date()
                if last_donation_date > datetime.date.today():
                    messages.error(request, "Last donation date cannot be in the future!")
                    return render(request, 'donor/registration.html')
                
                days_since_donation = (datetime.date.today() - last_donation_date).days
                if days_since_donation < 90:
                    eligibility = 'ineligible'
            except ValueError:
                messages.error(request, "Invalid last donation date format.")
                return render(request, 'donor/registration.html')

        # Create Django User
        user = User.objects.create_user(username=username, password=password, email=email)
        
        # Add User to donor Group
        group, _ = Group.objects.get_or_create(name='donor')
        user.groups.add(group)

        # Create user_table Profile
        u_tab = user_table.objects.create(
            LOGIN=user,
            name=full_name,
            email=email,
            phone=phone,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )

        # Create donor_table entry
        donor_table.objects.create(
            LOGIN=user,
            USER=u_tab,
            dob=dob_date,
            blood_group=blood_group,
            address=address,
            last_donation_date=last_donation_date,
            eligibility_status=eligibility
        )

        messages.success(request, "Registration successful! Please login.")
        return redirect('/myapp/loginpage/')

    return render(request, 'donor/registration.html')


#########################bloodbank##################

def bloodbank_home(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')
        
    check_and_update_timeouts()

    try:
        bloodbank_profile = blood_banks_table.objects.get(LOGIN=request.user)
    except blood_banks_table.DoesNotExist:
        messages.error(request, "Blood Bank profile not found.")
        return redirect('/myapp/loginpage/')

    if bloodbank_profile.status != 'active':
        messages.warning(request, "Your blood bank registration is currently pending administrative verification. Access is enabled once approved by the administrator.")
        logout(request)
        return redirect('/myapp/loginpage/')

    # Auto-initialize inventory for all 8 blood groups
    blood_groups = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
    
    for bg in blood_groups:
        blood_inventory_table.objects.get_or_create(
            BLOOD_BANK=bloodbank_profile,
            blood_group=bg,
            defaults={
                'units_available': '0',
                'last_updated': timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
            }
        )

    # Handle POST actions
    if request.method == "POST":
        action = request.POST.get('action')
        
        if action == "update_inventory":
            for bg in blood_groups:
                units = request.POST.get(f'units_{bg}', '0')
                try:
                    val = float(units)
                    if val < 0:
                        val = 0.0
                except (ValueError, TypeError):
                    val = 0.0
                blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile, blood_group=bg).update(
                    units_available=format_units(val),
                    last_updated=timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                )
            messages.success(request, "Inventory updated successfully!")
            return redirect('/myapp/bloodbank_home/')
            
        elif action == "add_donation":
            donor_id = request.POST.get('donor_id')
            blood_group = request.POST.get('blood_group')
            units_str = request.POST.get('units_donated', '1')
            unit_type = request.POST.get('unit_type', 'unit')
            
            units_to_add, ml_display = convert_to_units(units_str, unit_type)
            if units_to_add > round(750 / 350.0, 2):
                messages.error(request, "Invalid donation volume. A person can donate up to 750 ml only.")
                return redirect('/myapp/bloodbank_home/?tab=donations')
            
            raw_num = re.findall(r'[\d.]+', str(units_str))
            hist_units = str(int(float(raw_num[0]))) if (raw_num and float(raw_num[0]).is_integer()) else (raw_num[0] if raw_num else '1')
            
            try:
                donor_obj = donor_table.objects.get(id=donor_id)
                donation_history_table.objects.create(
                    DONOR=donor_obj,
                    BLOOD_BANK=bloodbank_profile,
                    donation_date=datetime.date.today(),
                    blood_group=blood_group,
                    units_donated=hist_units,
                    donation_type='Whole Blood'
                )

                donor_obj.last_donation_date = datetime.date.today()
                donor_obj.eligibility_status = 'ineligible'
                donor_obj.save()
                
                # Update inventory
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile, blood_group=blood_group).first()
                if inv_item:
                    try:
                        current = float(inv_item.units_available)
                    except (ValueError, TypeError):
                        current = 0.0
                    inv_item.units_available = format_units(current + units_to_add)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                else:
                    blood_inventory_table.objects.create(
                        BLOOD_BANK=bloodbank_profile,
                        blood_group=blood_group,
                        units_available=format_units(units_to_add),
                        last_updated=timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    )
                    
                messages.success(request, f"Donation of {ml_display} ({units_to_add} unit(s)) of {blood_group} recorded successfully! Total donations incremented.")
            except Exception as e:
                messages.error(request, f"Failed to record donation: {str(e)}")
            return redirect('/myapp/bloodbank_home/')
            
        elif action in ["fulfill_request", "supply_blood", "supply_low_donor_blood", "accept_request", "accept_blood_request"]:
            request_id = request.POST.get('request_id')
            try:
                req = blood_requests_table.objects.get(id=request_id)
                # Parse units needed (converts '350 ml' -> 1.0, '2 Units' -> 2.0, etc.)
                units_req = parse_units_required(req.units_required)

                # Check assigned donors and existing blood bank allocations
                assigned_donors_count = donor_response_table.objects.filter(
                    BLOOD_REQUEST=req,
                    response_status__in=['ASSIGNED', 'DONATED']
                ).count()
                existing_allocations = blood_allocation_table.objects.filter(
                    BLOOD_REQUEST=req,
                    status__in=['RESERVED', 'USED']
                )
                already_allocated = sum(a.units_allocated for a in existing_allocations)

                # Only remaining units will be supplied
                remaining_needed = max(0.0, units_req - assigned_donors_count - already_allocated)

                if remaining_needed <= 0:
                    messages.warning(request, f"Blood request REQ{req.id:04d} is already fully covered by assigned donor(s) / previous allocations. No remaining units need to be supplied.")
                    return redirect('/myapp/bloodbank_home/')

                # Check voluntary donor responses
                accepted_donors_count = donor_response_table.objects.filter(
                    BLOOD_REQUEST=req,
                    response_status__in=['ACCEPTED', 'ASSIGNED']
                ).count()
                is_low_donor = (accepted_donors_count < units_req)

                # Optional custom units to supply: clamped to remaining_needed
                units_to_supply_param = request.POST.get('units_to_supply')
                if units_to_supply_param:
                    try:
                        custom_target = parse_units_required(units_to_supply_param)
                        if 0 < custom_target <= remaining_needed:
                            target_units = custom_target
                        else:
                            target_units = remaining_needed
                    except Exception:
                        target_units = remaining_needed
                else:
                    target_units = remaining_needed
                
                # Check inventory
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile, blood_group=req.blood_group).first()
                if not inv_item:
                    messages.error(request, f"No inventory record found for blood group {req.blood_group}.")
                    return redirect('/myapp/bloodbank_home/')
                    
                try:
                    avail = float(inv_item.units_available)
                except (ValueError, TypeError):
                    avail = 0.0
                    
                if avail <= 0:
                    messages.error(request, f"Insufficient stock of {req.blood_group}! No units available in blood bank inventory to supply.")
                    return redirect('/myapp/bloodbank_home/')
                    
                if avail >= target_units:
                    # Fully allocated / reserved target units
                    allocated_units = target_units
                    inv_item.units_available = format_units(avail - allocated_units)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                    
                    reason_note = (
                        f"Supplied {format_units(allocated_units)} remaining unit(s) from blood bank inventory ({assigned_donors_count} unit(s) covered by assigned donors) for patient {req.patient_name} at {req.HOSPITAL.hospital_name}."
                        if assigned_donors_count > 0 else (
                            f"Supplied {allocated_units} unit(s) from blood bank inventory ({accepted_donors_count}/{units_req} donors available) for patient {req.patient_name} at {req.HOSPITAL.hospital_name}."
                            if is_low_donor else
                            f"Temporarily reserved {allocated_units} unit(s) for patient {req.patient_name} at {req.HOSPITAL.hospital_name}."
                        )
                    )

                    blood_allocation_table.objects.create(
                        BLOOD_REQUEST=req,
                        BLOOD_BANK=bloodbank_profile,
                        blood_group=req.blood_group,
                        units_allocated=int(round(allocated_units)) if allocated_units >= 1 else 1,
                        status='RESERVED',
                        notes=reason_note
                    )
                    
                    # Record transfusion details as draft for the allocated units
                    existing_bb_bags = transfusion_table.objects.filter(BLOOD_REQUEST=req, donor_id__startswith='BB-').count()
                    num_bags = max(1, int(math.ceil(allocated_units)))
                    for u in range(1, num_bags + 1):
                        bag_num = existing_bb_bags + u
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=f"BB-{bloodbank_profile.id:03d}",
                            blood_bag_id=f"BB-BAG-{req.id:04d}-{bag_num:02d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=bloodbank_profile.contact_person if bloodbank_profile.contact_person else bloodbank_profile.blood_bank_name,
                            clinical_notes=f"Draft: Fulfilled by {bloodbank_profile.blood_bank_name} ({req.blood_group})"
                        )

                    req.request_status = 'DISPATCHED'
                    req.save()
                    if assigned_donors_count > 0:
                        messages.success(request, f"Blood request REQ{req.id:04d} supplied successfully! {format_units(allocated_units)} remaining unit(s) deducted from inventory and recorded as draft in transfusion records ({assigned_donors_count} unit(s) covered by assigned donors).")
                    elif is_low_donor:
                        messages.success(request, f"Blood request REQ{req.id:04d} supplied successfully from blood bank inventory! {allocated_units} unit(s) deducted/reserved and recorded as draft in transfusion records.")
                    else:
                        messages.success(request, f"Blood request REQ{req.id:04d} fulfilled! {allocated_units} unit(s) temporarily deducted/reserved from inventory and recorded as draft in transfusion records. If unused, units will be restored.")
                else:
                    # Partially allocated / reserved
                    allocated_units = avail
                    inv_item.units_available = '0'
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                    
                    reason_note = (
                        f"Partially supplied {format_units(allocated_units)} unit(s) of remaining requirement from blood bank inventory ({assigned_donors_count} unit(s) covered by assigned donors) for patient {req.patient_name}."
                        if assigned_donors_count > 0 else (
                            f"Partially supplied {allocated_units} unit(s) from blood bank inventory ({accepted_donors_count}/{units_req} donors) for patient {req.patient_name}."
                            if is_low_donor else
                            f"Partially reserved {allocated_units} unit(s) for patient {req.patient_name}."
                        )
                    )

                    blood_allocation_table.objects.create(
                        BLOOD_REQUEST=req,
                        BLOOD_BANK=bloodbank_profile,
                        blood_group=req.blood_group,
                        units_allocated=int(round(allocated_units)) if allocated_units >= 1 else 1,
                        status='RESERVED',
                        notes=reason_note
                    )

                    # Record transfusion details as draft for the partially allocated units
                    existing_bb_bags = transfusion_table.objects.filter(BLOOD_REQUEST=req, donor_id__startswith='BB-').count()
                    num_bags = max(1, int(math.ceil(allocated_units)))
                    for u in range(1, num_bags + 1):
                        bag_num = existing_bb_bags + u
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=f"BB-{bloodbank_profile.id:03d}",
                            blood_bag_id=f"BB-BAG-{req.id:04d}-{bag_num:02d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=bloodbank_profile.contact_person if bloodbank_profile.contact_person else bloodbank_profile.blood_bank_name,
                            clinical_notes=f"Draft: Partially fulfilled by {bloodbank_profile.blood_bank_name} ({req.blood_group})"
                        )
                    
                    req.request_status = 'DISPATCHED'
                    req.save()
                    if is_low_donor or assigned_donors_count > 0:
                        messages.success(request, f"Blood request REQ{req.id:04d} partially supplied! {format_units(allocated_units)} unit(s) reserved from inventory, dispatched and recorded as draft in transfusion records.")
                    else:
                        messages.success(request, f"Blood request REQ{req.id:04d} partially fulfilled! {allocated_units} unit(s) reserved, dispatched and recorded as draft in transfusion records.")
            except Exception as e:
                messages.error(request, f"Failed to fulfill request: {str(e)}")
            return redirect('/myapp/bloodbank_home/')

        elif action == "return_unused_blood":
            allocation_id = request.POST.get('allocation_id')
            request_id = request.POST.get('request_id')
            try:
                alloc = None
                if allocation_id:
                    alloc = blood_allocation_table.objects.filter(id=allocation_id, BLOOD_BANK=bloodbank_profile, status='RESERVED').first()
                elif request_id:
                    alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST_id=request_id, BLOOD_BANK=bloodbank_profile, status='RESERVED').first()

                if alloc:
                    inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile, blood_group=alloc.blood_group).first()
                    if inv_item:
                        try:
                            avail = float(inv_item.units_available)
                        except (ValueError, TypeError):
                            avail = 0.0
                        inv_item.units_available = format_units(avail + alloc.units_allocated)
                        inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                        inv_item.save()
                    
                    alloc.status = 'RETURNED'
                    alloc.notes = f"Returned {alloc.units_allocated} unused unit(s) back to inventory on {datetime.date.today()}."
                    alloc.save()
                    
                    # Reopen request if not completed
                    req = alloc.BLOOD_REQUEST
                    if req.request_status == 'DISPATCHED':
                        req.request_status = 'APPROVED'
                        req.save()

                    # Remove transfusion details for this request as blood was returned
                    transfusion_table.objects.filter(BLOOD_REQUEST=req).delete()
                    
                    messages.success(request, f"{alloc.units_allocated} unit(s) of {alloc.blood_group} successfully restored back to blood bank inventory and transfusion details removed!")
                else:
                    if request_id:
                        req = blood_requests_table.objects.filter(id=request_id).first()
                        if req:
                            transfusion_table.objects.filter(BLOOD_REQUEST=req).delete()
                            if req.request_status == 'DISPATCHED':
                                req.request_status = 'APPROVED'
                                req.save()
                            messages.success(request, "Transfusion details removed and request reopened.")
            except Exception as e:
                messages.error(request, f"Failed to return blood to inventory: {str(e)}")
            return redirect('/myapp/bloodbank_home/')

        elif action in ["approve_appointment", "confirm_appointment"]:
            appointment_id = request.POST.get('appointment_id')
            try:
                appt = appointment_table.objects.get(id=appointment_id, BLOOD_BANK=bloodbank_profile)
                appt.status = 'APPROVED'
                appt.save()
                messages.success(request, f"Appointment #{appt.id} for {appt.USER.name} confirmed successfully!")
            except Exception as e:
                messages.error(request, f"Failed to confirm appointment: {str(e)}")
            return redirect('/myapp/bloodbank_home/')

        elif action == "reject_appointment":
            appointment_id = request.POST.get('appointment_id')
            try:
                appt = appointment_table.objects.get(id=appointment_id, BLOOD_BANK=bloodbank_profile)
                appt.status = 'REJECTED'
                appt.save()
                messages.info(request, f"Appointment #{appt.id} for {appt.USER.name} rejected.")
            except Exception as e:
                messages.error(request, f"Failed to reject appointment: {str(e)}")
            return redirect('/myapp/bloodbank_home/')

        elif action in ["mark_appointment_donated", "mark_donated"]:
            appointment_id = request.POST.get('appointment_id')
            units_param = request.POST.get('units_donated', '350')
            unit_type = request.POST.get('unit_type')
            
            units_to_add, ml_display = convert_to_units(units_param, unit_type)
            if units_to_add > round(750 / 350.0, 2):
                messages.error(request, "Invalid donation volume. A person can donate up to 750 ml only.")
                return redirect('/myapp/bloodbank_home/?tab=appointments')

            raw_num = re.findall(r'[\d.]+', str(units_param))
            units_str = str(int(float(raw_num[0]))) if (raw_num and float(raw_num[0]).is_integer()) else (raw_num[0] if raw_num else '350')

            try:
                appt = appointment_table.objects.get(id=appointment_id, BLOOD_BANK=bloodbank_profile)
                donor_obj = donor_table.objects.filter(USER=appt.USER).first()
                if not donor_obj:
                    donor_obj = donor_table.objects.filter(LOGIN=appt.USER.LOGIN).first()
                if not donor_obj:
                    pat_profile = patient_table.objects.filter(USER=appt.USER).first() or patient_table.objects.filter(LOGIN=appt.USER.LOGIN).first()
                    bg = pat_profile.blood_group if pat_profile and pat_profile.blood_group else 'O+'
                    donor_obj = donor_table.objects.create(
                        LOGIN=appt.USER.LOGIN,
                        USER=appt.USER,
                        dob=pat_profile.dob if pat_profile and pat_profile.dob else datetime.date(2000, 1, 1),
                        blood_group=bg,
                        address=pat_profile.address if pat_profile and pat_profile.address else (appt.USER.email or 'Kozhikode, Kerala'),
                        eligibility_status='ineligible',
                        last_donation_date=datetime.date.today()
                    )
                donor_bg = donor_obj.blood_group or 'O+'

                # 1. Create donation_history_table record
                donation_history_table.objects.create(
                    DONOR=donor_obj,
                    BLOOD_BANK=bloodbank_profile,
                    donation_date=datetime.date.today(),
                    blood_group=donor_bg,
                    units_donated=units_str,
                    donation_type='Whole Blood'
                )

                # 2. Update donor status
                donor_obj.last_donation_date = datetime.date.today()
                donor_obj.eligibility_status = 'ineligible'
                donor_obj.save()

                # 3. Increment blood inventory
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile, blood_group=donor_bg).first()
                if inv_item:
                    try:
                        curr_val = float(inv_item.units_available)
                    except (ValueError, TypeError):
                        curr_val = 0.0
                    inv_item.units_available = format_units(curr_val + units_to_add)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                else:
                    blood_inventory_table.objects.create(
                        BLOOD_BANK=bloodbank_profile,
                        blood_group=donor_bg,
                        units_available=format_units(units_to_add),
                        last_updated=timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    )

                # 4. Mark appointment as COMPLETED
                appt.status = 'COMPLETED'
                appt.save()

                messages.success(request, f"Donation from {appt.USER.name} recorded successfully! {units_to_add} unit(s) ({ml_display}) of {donor_bg} added to blood bank inventory and donor total donation incremented.")
            except Exception as e:
                messages.error(request, f"Failed to record donation: {str(e)}")

            redirect_tab = request.POST.get('redirect_tab', 'appointments')
            if redirect_tab == 'dashboard':
                return redirect('/myapp/bloodbank_home/')
            return redirect('/myapp/bloodbank_home/?tab=appointments')

    # Get data for templates
    inventory_qs = blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile)
    inventory_dict = {item.blood_group: item for item in inventory_qs}
    latest_update = "Never"
    from django.db.models import Max
    try:
        latest_update_val = inventory_qs.aggregate(Max('last_updated'))['last_updated__max']
        if latest_update_val:
            latest_update = latest_update_val
    except Exception:
        pass
    
    active_allocations = blood_allocation_table.objects.filter(BLOOD_BANK=bloodbank_profile, status='RESERVED').order_by('-id')
    reserved_by_bg = {}
    for alloc in active_allocations:
        reserved_by_bg[alloc.blood_group] = reserved_by_bg.get(alloc.blood_group, 0) + alloc.units_allocated

    total_units = 0.0
    total_reserved_units = 0
    low_stock_alerts = 0
    for bg, item in inventory_dict.items():
        try:
            val = float(item.units_available)
        except (ValueError, TypeError):
            val = 0.0
        res = reserved_by_bg.get(bg, 0)
        item.reserved = res
        item.total_stock = format_units(val + res)
        total_units += val
        total_reserved_units += res
        if val < 5:  # Define low stock alert limit as < 5 units
            low_stock_alerts += 1
            item.low_stock = True
        else:
            item.low_stock = False

    # Recent supply logs (limit to 10)
    received_logs = donation_history_table.objects.filter(BLOOD_BANK=bloodbank_profile).order_by('-id')[:5]
    dispatched_logs = blood_requests_table.objects.filter(request_status='COMPLETED', HOSPITAL__isnull=False).order_by('-id')[:5]
    
    # Combined supply logs
    recent_logs = []
    for log in received_logs:
        recent_logs.append({
            'type': 'Received',
            'units': log.display_units,
            'blood_group': log.blood_group,
            'source': log.DONOR.USER.name,
            'time': log.donation_date.strftime('%Y-%m-%d'),
            'icon': 'bi-arrow-down-left-circle-fill text-success',
        })
    for log in dispatched_logs:
        recent_logs.append({
            'type': 'Dispatched',
            'units': log.units_required,
            'blood_group': log.blood_group,
            'source': log.HOSPITAL.hospital_name if log.HOSPITAL else 'Hospital',
            'time': log.verified_at or log.created_at,
            'icon': 'bi-arrow-up-right-circle-fill text-danger',
        })
    
    # Sort recent logs by time (simplistic sort since it's strings/dates)
    recent_logs = sorted(recent_logs, key=lambda x: x['time'], reverse=True)[:10]

    # Donors list for new donation dropdown
    donors = donor_table.objects.all()

    # View requests (Pending/Approved in system)
    all_requests = list(blood_requests_table.objects.all().order_by('-id'))
    def parse_created_at(req):
        c_at = str(req.created_at or '').strip()
        try:
            return datetime.datetime.strptime(c_at[:19], '%Y-%m-%d %H:%M:%S')
        except Exception:
            try:
                return datetime.datetime.strptime(c_at[:10], '%Y-%m-%d')
            except Exception:
                return datetime.datetime.min

    all_requests.sort(key=lambda r: (parse_created_at(r), r.id or 0), reverse=True)

    pending_requests = list(blood_requests_table.objects.filter(request_status='APPROVED').order_by('-id')) # those approved by hospital that need blood bank fulfillment
    bb_loc = bloodbank_profile.address if (bloodbank_profile and bloodbank_profile.address) else (bloodbank_profile.blood_bank_name if bloodbank_profile else 'Kozhikode, Kerala')
    pending_requests = rank_blood_requests_by_distance(pending_requests, bb_loc)

    for req in pending_requests:
        req_units_float = parse_units_required(req.units_required)
        accepted_count = donor_response_table.objects.filter(
            BLOOD_REQUEST=req,
            response_status__in=['ACCEPTED', 'ASSIGNED']
        ).count()
        compatible_count = donor_table.objects.filter(
            blood_group=req.blood_group,
            eligibility_status='eligible'
        ).count()

        bb_item = blood_inventory_table.objects.filter(BLOOD_BANK=bloodbank_profile, blood_group=req.blood_group).first()
        avail_bb_stock = 0.0
        if bb_item and bb_item.units_available:
            try:
                avail_bb_stock = float(bb_item.units_available)
            except (ValueError, TypeError):
                avail_bb_stock = 0.0

        assigned_count = donor_response_table.objects.filter(
            BLOOD_REQUEST=req,
            response_status__in=['ASSIGNED', 'DONATED']
        ).count()
        existing_allocs = blood_allocation_table.objects.filter(
            BLOOD_REQUEST=req,
            status__in=['RESERVED', 'USED']
        )
        allocated_bb = sum(a.units_allocated for a in existing_allocs)
        remaining_units = max(0.0, req_units_float - assigned_count - allocated_bb)

        req.accepted_donor_count = accepted_count
        req.assigned_donor_count = assigned_count
        req.allocated_bb_units = allocated_bb
        req.remaining_units = format_units(remaining_units)
        req.remaining_units_float = remaining_units
        req.is_fully_assigned = (remaining_units <= 0)
        req.required_units_count = int(req_units_float) if req_units_float.is_integer() else round(req_units_float, 2)
        req.shortfall_units = format_units(max(0, req_units_float - accepted_count))
        req.compatible_donor_count = compatible_count
        req.bb_stock = format_units(avail_bb_stock)
        req.bb_can_supply = (avail_bb_stock >= remaining_units and avail_bb_stock > 0 and remaining_units > 0)
        req.is_low_donor_availability = (accepted_count < req_units_float) or (compatible_count < req_units_float)

    low_donor_requests = [r for r in pending_requests if r.is_low_donor_availability]
    low_donor_requests_count = len(low_donor_requests)

    nearby_hospitals = get_nearest_hospitals(bb_loc, limit=6)
    nearby_donors = get_nearest_donors(bb_loc, limit=12)

    # Accepted donors list
    accepted_donors = donor_response_table.objects.all().order_by('-id')

    # Donation history records
    donations = list(donation_history_table.objects.filter(BLOOD_BANK=bloodbank_profile).order_by('-id'))
    for don in donations:
        u_val, _ = convert_to_units(don.units_donated)
        fmt = format_units(u_val)
        unit_label = "Unit" if fmt == "1" else "Units"
        don.display_units = f"{fmt} {unit_label}"

    # Transfusion records
    transfusions = list(transfusion_table.objects.all().order_by('-id'))
    for tf in transfusions:
        is_bb = (
            tf.donor_id.startswith('BB-') or
            tf.blood_bag_id.startswith('BB-BAG-') or
            blood_allocation_table.objects.filter(BLOOD_REQUEST=tf.BLOOD_REQUEST, BLOOD_BANK__isnull=False).exists()
        )
        tf.is_blood_bank_fulfilled = is_bb
        can_return = (
            is_bb and
            (tf.BLOOD_REQUEST.request_status in ['DISPATCHED', 'APPROVED'] or
             blood_allocation_table.objects.filter(BLOOD_REQUEST=tf.BLOOD_REQUEST, status='RESERVED').exists())
        )
        tf.can_return_to_bb = can_return
        is_draft = (tf.BLOOD_REQUEST.request_status != 'COMPLETED') or tf.clinical_notes.startswith('Draft') or ('draft' in tf.clinical_notes.lower())
        tf.is_draft = is_draft

    # Notifications (hospital emergency requests & blood supply alerts)
    notifications = []
    
    # Notify blood bank about requests needing fulfillment
    for r in low_donor_requests:
        notifications.append({
            'title': '🩸 Blood Request Supply Needed',
            'message': f"Request REQ{r.id:04d} ({r.blood_group}, {r.units_required}) at {r.HOSPITAL.hospital_name} requires units ({r.accepted_donor_count}/{r.units_required} donors available). Blood bank supply recommended.",
            'time': f"Required by: {r.required_date or 'Immediate'}",
            'icon': 'bi-droplet-half',
            'class': 'bg-yellow-light',
            'is_emergency': False
        })

    hospital_emergencies = blood_requests_table.objects.filter(
        emergency='yes',
        request_status='APPROVED',
        PATIENT__LOGIN__username='hospital_emergency'
    ).order_by('-id')

    for req in hospital_emergencies:
        notifications.append({
            'title': '🚨 Hospital Emergency Request',
            'message': f"Emergency: {req.blood_group} blood ({req.units_required} units) required at {req.HOSPITAL.hospital_name}.",
            'time': f"Published on {req.created_at}",
            'icon': 'bi-exclamation-triangle-fill',
            'class': 'bg-red-light',
            'is_emergency': True
        })

    # Appointments
    incoming_appointments = list(appointment_table.objects.filter(BLOOD_BANK=bloodbank_profile).order_by('-appointment_date', '-id'))
    confirmed_appointments = [a for a in incoming_appointments if a.status == 'APPROVED']
    pending_appointments = [a for a in incoming_appointments if a.status == 'PENDING']
    for appt in incoming_appointments:
        d = donor_table.objects.filter(USER=appt.USER).first()
        if not d:
            d = donor_table.objects.filter(LOGIN=appt.USER.LOGIN).first()
        appt.donor_blood_group = d.blood_group if d else "N/A"

    for appt in incoming_appointments[:10]:
        if appt.status == 'PENDING':
            notifications.append({
                'title': '📅 New Appointment Request',
                'message': f"Voluntary donor {appt.USER.name} requested an appointment on {appt.appointment_date} ({appt.time_slot}) for {appt.purpose}. Review and confirm slot in Appointments.",
                'time': f"{appt.appointment_date} {appt.time_slot}",
                'icon': 'bi-calendar-plus-fill',
                'class': 'bg-blue-light',
                'is_emergency': False
            })
        elif appt.status == 'APPROVED':
            notifications.append({
                'title': '✅ Appointment Confirmed (Inventory Expected Inflow)',
                'message': f"Appointment #{appt.id} for {appt.USER.name} ({appt.donor_blood_group}) on {appt.appointment_date} ({appt.time_slot}) is confirmed. Expected blood inventory intake.",
                'time': f"{appt.appointment_date}",
                'icon': 'bi-check-circle-fill',
                'class': 'bg-green-light',
                'is_emergency': False
            })

    context = {
        'profile': bloodbank_profile,
        'user_table': bloodbank_profile.LOGIN,
        'inventory': inventory_dict,
        'total_units': total_units,
        'total_reserved_units': total_reserved_units,
        'active_allocations': active_allocations,
        'low_stock_alerts': low_stock_alerts,
        'recent_logs': recent_logs,
        'donors': donors,
        'all_requests': all_requests,
        'pending_requests': pending_requests,
        'low_donor_requests': low_donor_requests,
        'low_donor_requests_count': low_donor_requests_count,
        'accepted_donors': accepted_donors,
        'donations': donations,
        'transfusions': transfusions,
        'latest_update': latest_update,
        'notifications': notifications,
        'nearby_hospitals': nearby_hospitals,
        'nearby_donors': nearby_donors,
        'incoming_appointments': incoming_appointments,
        'confirmed_appointments': confirmed_appointments,
        'pending_appointments': pending_appointments,
        'user_location': bb_loc,
    }
    return render(request, 'bloodbank/bloodbank_home.html', context)

def bloodbank_registration(request):
    if request.method == 'POST':
        bloodbank_name = request.POST.get('bloodbank_name', '').strip()
        license_number = request.POST.get('license_number', '').strip()
        contact_person = request.POST.get('contact_person', '').strip()
        address = request.POST.get('address', '').strip()
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        # Validation
        if not username:
            messages.error(request, "Username is required!")
            return render(request, 'bloodbank/registration.html')

        if password != confirm_password:
            messages.error(request, "Passwords do not match!")
            return render(request, 'bloodbank/registration.html')

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "Username is already taken!")
            return render(request, 'bloodbank/registration.html')

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email is already registered!")
            return render(request, 'bloodbank/registration.html')

        # Email format validation
        if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            messages.error(request, "Please enter a valid email address!")
            return render(request, 'bloodbank/registration.html')

        # Phone number validation (exactly 10 digits)
        if not re.match(r'^\d{10}$', phone):
            messages.error(request, "Phone number must be exactly 10 digits!")
            return render(request, 'bloodbank/registration.html')

        # Create Django User
        user = User.objects.create_user(username=username, password=password, email=email)
        
        # Add User to bloodbank Group
        group, _ = Group.objects.get_or_create(name='bloodbank')
        user.groups.add(group)

        # Create user_table profile
        u_tab = user_table.objects.create(
            LOGIN=user,
            name=bloodbank_name,
            email=email,
            phone=phone,
            role='bloodbank',
            status='pending',
            created_at=datetime.date.today()
        )

        # Create blood_banks_table entry
        blood_banks_table.objects.create(
            LOGIN=user,
            blood_bank_name=bloodbank_name,
            license_number=license_number,
            address=address,
            contact_person=contact_person,
            phone=phone,
            email=email,
            status='pending'
        )

        messages.success(request, "Registration submitted successfully! Your blood bank registration is pending administrative approval. You will be able to log in once verified by the administrator.")
        return redirect('/myapp/loginpage/')

    return render(request, 'bloodbank/registration.html')

#######################hospital########################

def hospital_home(request):
    return redirect('/myapp/hospital_dashboard/')

def hospital_registration(request):
    if request.method == 'POST':
        hospital_name = request.POST.get('hospital_name', '').strip()
        license_number = request.POST.get('license_number', '').strip()
        address = request.POST.get('address', '').strip()
        contact_person = request.POST.get('contact_person', '').strip()
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        # Validation
        if not username:
            messages.error(request, "Username is required!")
            return render(request, 'hospital/registration.html')

        if password != confirm_password:
            messages.error(request, "Passwords do not match!")
            return render(request, 'hospital/registration.html')

        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, "Username is already taken!")
            return render(request, 'hospital/registration.html')

        if User.objects.filter(email__iexact=email).exists():
            messages.error(request, "Email is already registered!")
            return render(request, 'hospital/registration.html')

        # Email format validation
        if not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            messages.error(request, "Please enter a valid email address!")
            return render(request, 'hospital/registration.html')

        # Phone number validation (exactly 10 digits)
        if not re.match(r'^\d{10}$', phone):
            messages.error(request, "Phone number must be exactly 10 digits!")
            return render(request, 'hospital/registration.html')

        # Create Django User
        user = User.objects.create_user(username=username, password=password, email=email)
        
        # Add User to hospital Group
        group, _ = Group.objects.get_or_create(name='hospital')
        user.groups.add(group)

        # Create user_table Profile
        u_tab = user_table.objects.create(
            LOGIN=user,
            name=hospital_name,
            email=email,
            phone=phone,
            role='hospital',
            status='pending',
            created_at=datetime.date.today()
        )

        has_blood_bank = request.POST.get('has_blood_bank', 'no')

        # Create hospitl_table entry
        h_entry = hospitl_table.objects.create(
            LOGIN=user,
            USER=u_tab,
            hospital_name=hospital_name,
            license_number=license_number,
            address=address,
            contact_person=contact_person,
            phone=phone,
            email=email,
            status='pending',
            has_blood_bank=has_blood_bank
        )

        if has_blood_bank == 'yes':
            ensure_hospital_blood_bank(h_entry)

        messages.success(request, "Registration submitted successfully! Your hospital registration is pending administrative approval. You will be able to log in once verified by the administrator.")
        return redirect('/myapp/loginpage/')

    return render(request, 'hospital/registration.html')


def hospital_dashboard(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')
        
    check_and_update_timeouts()
        
    try:
        hospital_profile = hospitl_table.objects.get(LOGIN=request.user)
    except Exception:
        hospital_profile = None

    if not hospital_profile:
        messages.error(request, "Hospital profile not found.")
        return redirect('/myapp/loginpage/')

    if hospital_profile.status == 'suspended':
        messages.error(request, "Your hospital account has been suspended by the administrator. Access is disabled.")
        logout(request)
        return redirect('/myapp/loginpage/')
    elif hospital_profile.status != 'active':
        messages.warning(request, "Your hospital registration is currently pending administrative verification. Access is enabled once approved by the administrator.")
        logout(request)
        return redirect('/myapp/loginpage/')

    # Check/Create associated blood bank if has_blood_bank is 'yes'
    bb_profile = None
    if hospital_profile.has_blood_bank == 'yes':
        bb_profile = ensure_hospital_blood_bank(hospital_profile)

    # Handle POST to update inventory, assign donor, or manage appointments
    if request.method == "POST":
        action = request.POST.get('action')
        if action == "update_hospital_inventory" and bb_profile:
            blood_groups = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
            for bg in blood_groups:
                units = request.POST.get(f'units_{bg}', '0')
                try:
                    val = float(units)
                    if val < 0:
                        val = 0.0
                except (ValueError, TypeError):
                    val = 0.0
                blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group=bg).update(
                    units_available=format_units(val),
                    last_updated=timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                )
            messages.success(request, "Hospital Blood Bank Inventory updated successfully!")
            redirect_tab = request.POST.get('redirect_tab')
            if redirect_tab:
                return redirect(f'/myapp/hospital_dashboard/?tab={redirect_tab}')
            return redirect('/myapp/hospital_dashboard/')

        elif action in ["fulfill_request", "supply_blood", "supply_low_donor_blood", "accept_request", "accept_blood_request"] and bb_profile:
            request_id = request.POST.get('request_id')
            redirect_tab = request.POST.get('redirect_tab', 'inventory')
            try:
                req = blood_requests_table.objects.get(id=request_id)
                # Parse units needed (converts '350 ml' -> 1.0, '2 Units' -> 2.0, etc.)
                units_req = parse_units_required(req.units_required)

                # Check assigned donors and existing blood bank allocations
                assigned_donors_count = donor_response_table.objects.filter(
                    BLOOD_REQUEST=req,
                    response_status__in=['ASSIGNED', 'DONATED']
                ).count()
                existing_allocations = blood_allocation_table.objects.filter(
                    BLOOD_REQUEST=req,
                    status__in=['RESERVED', 'USED']
                )
                already_allocated = sum(a.units_allocated for a in existing_allocations)

                # Only remaining units will be supplied
                remaining_needed = max(0.0, units_req - assigned_donors_count - already_allocated)

                if remaining_needed <= 0:
                    messages.warning(request, f"Blood request REQ{req.id:04d} is already fully covered by assigned donor(s) / previous allocations. No remaining units need to be supplied.")
                    return redirect(f'/myapp/hospital_dashboard/?tab={redirect_tab}')

                # Check voluntary donor responses
                accepted_donors_count = donor_response_table.objects.filter(
                    BLOOD_REQUEST=req,
                    response_status__in=['ACCEPTED', 'ASSIGNED']
                ).count()
                is_low_donor = (accepted_donors_count < units_req)

                # Optional custom units to supply: clamped to remaining_needed
                units_to_supply_param = request.POST.get('units_to_supply')
                if units_to_supply_param:
                    try:
                        custom_target = parse_units_required(units_to_supply_param)
                        if 0 < custom_target <= remaining_needed:
                            target_units = custom_target
                        else:
                            target_units = remaining_needed
                    except Exception:
                        target_units = remaining_needed
                else:
                    target_units = remaining_needed
                
                # Check inventory of hospital's blood bank
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group=req.blood_group).first()
                if not inv_item:
                    messages.error(request, f"No inventory record found in hospital blood bank for blood group {req.blood_group}.")
                    return redirect(f'/myapp/hospital_dashboard/?tab={redirect_tab}')
                    
                try:
                    avail = float(inv_item.units_available)
                except (ValueError, TypeError):
                    avail = 0.0
                    
                if avail <= 0:
                    messages.error(request, f"Insufficient stock of {req.blood_group}! No units available in hospital blood bank inventory to supply.")
                    return redirect(f'/myapp/hospital_dashboard/?tab={redirect_tab}')
                    
                if avail >= target_units:
                    # Fully allocated / reserved target units
                    allocated_units = target_units
                    inv_item.units_available = format_units(avail - allocated_units)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                    
                    reason_note = (
                        f"Supplied {format_units(allocated_units)} remaining unit(s) from {bb_profile.blood_bank_name} ({assigned_donors_count} unit(s) covered by assigned donors) for patient {req.patient_name} at {req.HOSPITAL.hospital_name}."
                        if assigned_donors_count > 0 else (
                            f"Supplied {allocated_units} unit(s) from {bb_profile.blood_bank_name} ({accepted_donors_count}/{units_req} donors available) for patient {req.patient_name} at {req.HOSPITAL.hospital_name}."
                            if is_low_donor else
                            f"Temporarily reserved {allocated_units} unit(s) from {bb_profile.blood_bank_name} for patient {req.patient_name} at {req.HOSPITAL.hospital_name}."
                        )
                    )

                    blood_allocation_table.objects.create(
                        BLOOD_REQUEST=req,
                        BLOOD_BANK=bb_profile,
                        blood_group=req.blood_group,
                        units_allocated=int(round(allocated_units)) if allocated_units >= 1 else 1,
                        status='RESERVED',
                        notes=reason_note
                    )
                    
                    # Record transfusion details as draft for the allocated units
                    existing_bb_bags = transfusion_table.objects.filter(BLOOD_REQUEST=req, donor_id__startswith='BB-').count()
                    num_bags = max(1, int(math.ceil(allocated_units)))
                    for u in range(1, num_bags + 1):
                        bag_num = existing_bb_bags + u
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=f"BB-{bb_profile.id:03d}",
                            blood_bag_id=f"BB-BAG-{req.id:04d}-{bag_num:02d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=hospital_profile.contact_person if hospital_profile.contact_person else hospital_profile.hospital_name,
                            clinical_notes=f"Draft: Fulfilled by {bb_profile.blood_bank_name} ({req.blood_group})"
                        )

                    req.request_status = 'DISPATCHED'
                    req.save()
                    if assigned_donors_count > 0:
                        messages.success(request, f"Blood request REQ{req.id:04d} supplied successfully! {format_units(allocated_units)} remaining unit(s) deducted from hospital blood bank inventory and recorded as draft in transfusion records ({assigned_donors_count} unit(s) covered by assigned donors).")
                    elif is_low_donor:
                        messages.success(request, f"Blood request REQ{req.id:04d} supplied successfully from hospital blood bank inventory! {allocated_units} unit(s) deducted/reserved and recorded as draft in transfusion records.")
                    else:
                        messages.success(request, f"Blood request REQ{req.id:04d} fulfilled! {allocated_units} unit(s) temporarily deducted/reserved from hospital blood bank inventory and recorded as draft in transfusion records. If unused, units will be restored.")
                else:
                    # Partially allocated / reserved
                    allocated_units = avail
                    inv_item.units_available = '0'
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                    
                    reason_note = (
                        f"Partially supplied {format_units(allocated_units)} unit(s) of remaining requirement from {bb_profile.blood_bank_name} ({assigned_donors_count} unit(s) covered by assigned donors) for patient {req.patient_name}."
                        if assigned_donors_count > 0 else (
                            f"Partially supplied {allocated_units} unit(s) from {bb_profile.blood_bank_name} ({accepted_donors_count}/{units_req} donors) for patient {req.patient_name}."
                            if is_low_donor else
                            f"Partially reserved {allocated_units} unit(s) from {bb_profile.blood_bank_name} for patient {req.patient_name}."
                        )
                    )

                    blood_allocation_table.objects.create(
                        BLOOD_REQUEST=req,
                        BLOOD_BANK=bb_profile,
                        blood_group=req.blood_group,
                        units_allocated=int(round(allocated_units)) if allocated_units >= 1 else 1,
                        status='RESERVED',
                        notes=reason_note
                    )

                    existing_bb_bags = transfusion_table.objects.filter(BLOOD_REQUEST=req, donor_id__startswith='BB-').count()
                    num_bags = max(1, int(math.ceil(allocated_units)))
                    for u in range(1, num_bags + 1):
                        bag_num = existing_bb_bags + u
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=f"BB-{bb_profile.id:03d}",
                            blood_bag_id=f"BB-BAG-{req.id:04d}-{bag_num:02d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=hospital_profile.contact_person if hospital_profile.contact_person else hospital_profile.hospital_name,
                            clinical_notes=f"Draft: Partially fulfilled by {bb_profile.blood_bank_name} ({req.blood_group})"
                        )
                    
                    req.request_status = 'DISPATCHED'
                    req.save()
                    if is_low_donor or assigned_donors_count > 0:
                        messages.success(request, f"Blood request REQ{req.id:04d} partially supplied! {format_units(allocated_units)} unit(s) reserved from hospital blood bank inventory, dispatched and recorded as draft in transfusion records.")
                    else:
                        messages.success(request, f"Blood request REQ{req.id:04d} partially fulfilled! {allocated_units} unit(s) reserved from hospital blood bank inventory, dispatched and recorded as draft in transfusion records.")
            except Exception as e:
                messages.error(request, f"Failed to fulfill request: {str(e)}")
            return redirect(f'/myapp/hospital_dashboard/?tab={redirect_tab}')

        elif action == "return_unused_blood" and bb_profile:
            allocation_id = request.POST.get('allocation_id')
            request_id = request.POST.get('request_id')
            redirect_tab = request.POST.get('redirect_tab', 'inventory')
            try:
                alloc = None
                if allocation_id:
                    alloc = blood_allocation_table.objects.filter(id=allocation_id, BLOOD_BANK=bb_profile, status='RESERVED').first()
                elif request_id:
                    alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST_id=request_id, BLOOD_BANK=bb_profile, status='RESERVED').first()

                if alloc:
                    inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group=alloc.blood_group).first()
                    if inv_item:
                        try:
                            avail = float(inv_item.units_available)
                        except (ValueError, TypeError):
                            avail = 0.0
                        inv_item.units_available = format_units(avail + alloc.units_allocated)
                        inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                        inv_item.save()
                    
                    alloc.status = 'RETURNED'
                    alloc.notes = f"Returned {alloc.units_allocated} unused unit(s) back to hospital blood bank inventory on {datetime.date.today()}."
                    alloc.save()
                    
                    # Reopen request if not completed
                    req = alloc.BLOOD_REQUEST
                    if req.request_status == 'DISPATCHED':
                        req.request_status = 'APPROVED'
                        req.save()

                    # Remove draft transfusion details created for this blood bank fulfillment
                    transfusion_table.objects.filter(BLOOD_REQUEST=req, donor_id=f"BB-{bb_profile.id:03d}").delete()
                    
                    messages.success(request, f"{alloc.units_allocated} unit(s) of {alloc.blood_group} successfully restored back to hospital blood bank inventory and draft transfusion details removed!")
                else:
                    messages.error(request, "No active reserved allocation found to return.")
            except Exception as e:
                messages.error(request, f"Failed to return blood to inventory: {str(e)}")
            return redirect(f'/myapp/hospital_dashboard/?tab={redirect_tab}')

        elif action == "assign_donor":
            response_id = request.POST.get('response_id')
            try:
                resp = donor_response_table.objects.get(id=response_id, BLOOD_REQUEST__HOSPITAL=hospital_profile)
                resp.response_status = 'ASSIGNED'
                resp.save()
                # Ensure the blood request remains APPROVED (active) and NOT completed upon donor assignment.
                # Request is only marked COMPLETED after transfusion details are recorded in hospital_save_transfusion.
                req = resp.BLOOD_REQUEST
                if req and req.request_status != 'COMPLETED':
                    req.request_status = 'APPROVED'
                    req.save()

                # Verify transfusion request and record for the assigned donor
                donor_ref = f"DONOR{resp.DONOR.id:03d}"
                staff_display = hospital_profile.hospital_name or hospital_profile.contact_person or 'Hospital Medical Staff'
                verified_notes = f"Verified: Assigned Donor {resp.DONOR.USER.name} ({resp.DONOR.blood_group}) verified for transfusion."

                tx_record = transfusion_table.objects.filter(
                    BLOOD_REQUEST=req,
                    donor_id__in=[donor_ref, str(resp.DONOR.id)]
                ).first()

                if tx_record:
                    tx_record.donor_id = donor_ref
                    tx_record.staff_name = staff_display
                    tx_record.clinical_notes = verified_notes
                    tx_record.transfusion_date = datetime.date.today()
                    tx_record.save()
                else:
                    placeholder_tx = transfusion_table.objects.filter(
                        BLOOD_REQUEST=req,
                        donor_id='ASSIGNED_DONOR'
                    ).first()
                    if placeholder_tx:
                        placeholder_tx.donor_id = donor_ref
                        placeholder_tx.blood_bag_id = f"BAG-ASSIGNED-{resp.DONOR.id:03d}-{req.id:04d}"
                        placeholder_tx.quantity = "1 Unit"
                        placeholder_tx.transfusion_date = datetime.date.today()
                        placeholder_tx.staff_name = staff_display
                        placeholder_tx.clinical_notes = verified_notes
                        placeholder_tx.save()
                    else:
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=donor_ref,
                            blood_bag_id=f"BAG-ASSIGNED-{resp.DONOR.id:03d}-{req.id:04d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=staff_display,
                            clinical_notes=verified_notes
                        )

                messages.success(request, f"Donor {resp.DONOR.USER.name} assigned successfully! All contact and clinical details are verified.")
            except Exception as e:
                messages.error(request, f"Failed to assign donor: {str(e)}")
            return redirect('/myapp/hospital_dashboard/')

        elif action in ["record_assigned_donation", "record_donation", "record_donor_donation"]:
            response_id = request.POST.get('response_id')
            units_param = request.POST.get('units_donated', '1 Unit')
            blood_bag_id = request.POST.get('blood_bag_id')
            staff_name = request.POST.get('staff_name')
            clinical_notes = request.POST.get('clinical_notes')
            try:
                resp = donor_response_table.objects.get(id=response_id, BLOOD_REQUEST__HOSPITAL=hospital_profile)
                donor_obj = resp.DONOR
                req = resp.BLOOD_REQUEST

                donor_ref = f"DONOR{donor_obj.id:03d}"
                staff_display = staff_name.strip() if (staff_name and staff_name.strip()) else (hospital_profile.hospital_name or hospital_profile.contact_person or 'Hospital Medical Staff')
                bag_id_display = blood_bag_id.strip() if (blood_bag_id and blood_bag_id.strip()) else f"BAG-RECORDED-{donor_obj.id:03d}-{req.id:04d}"
                units_display = units_param.strip() if (units_param and units_param.strip()) else '1 Unit'
                notes_display = clinical_notes.strip() if (clinical_notes and clinical_notes.strip()) else f"Blood donation completed for patient {req.patient_name or (req.PATIENT.name if req.PATIENT else 'Patient')}."

                today = datetime.date.today()
                now_str = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')

                # 1. Create or update donation_history_table record
                alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=req).first()
                linked_bb = alloc.BLOOD_BANK if (alloc and alloc.BLOOD_BANK) else None

                donation_rec, created = donation_history_table.objects.get_or_create(
                    DONOR=donor_obj,
                    BLOOD_REQUEST=req,
                    defaults={
                        'HOSPITAL': hospital_profile,
                        'BLOOD_BANK': linked_bb,
                        'donation_date': today,
                        'blood_group': donor_obj.blood_group or req.blood_group,
                        'units_donated': units_display,
                        'donation_type': 'Whole Blood'
                    }
                )
                if not created:
                    donation_rec.units_donated = units_display
                    donation_rec.donation_date = today
                    donation_rec.save()

                # 2. Update donor profile
                donor_obj.last_donation_date = today
                donor_obj.eligibility_status = 'ineligible'
                donor_obj.save()

                # 3. Update response status to DONATED
                resp.response_status = 'DONATED'
                resp.response_time = now_str
                resp.save()

                # 4. Create or update transfusion log
                tx_record = transfusion_table.objects.filter(
                    BLOOD_REQUEST=req,
                    donor_id__in=[donor_ref, str(donor_obj.id)]
                ).first()
                if not tx_record:
                    placeholder_tx = transfusion_table.objects.filter(
                        BLOOD_REQUEST=req,
                        donor_id='ASSIGNED_DONOR'
                    ).first()
                    if placeholder_tx:
                        tx_record = placeholder_tx

                if tx_record:
                    tx_record.donor_id = donor_ref
                    tx_record.blood_bag_id = bag_id_display
                    tx_record.quantity = units_display
                    tx_record.transfusion_date = today
                    tx_record.staff_name = staff_display
                    tx_record.clinical_notes = notes_display
                    tx_record.save()
                else:
                    transfusion_table.objects.create(
                        BLOOD_REQUEST=req,
                        donor_id=donor_ref,
                        blood_bag_id=bag_id_display,
                        quantity=units_display,
                        transfusion_date=today,
                        staff_name=staff_display,
                        clinical_notes=notes_display
                    )

                # 5. Check if request is fully fulfilled or remains active for remaining units
                req_units_int = parse_units_required(req.units_required)
                donated_count = donor_response_table.objects.filter(BLOOD_REQUEST=req, response_status='DONATED').count()
                if donated_count >= req_units_int:
                    req.request_status = 'COMPLETED'
                    req.save()
                    finalize_fulfilled_blood_request(req)
                    status_note = f" Blood request REQ{req.id:04d} is now fully fulfilled."
                else:
                    if req.request_status != 'COMPLETED':
                        req.request_status = 'APPROVED'
                        req.save()
                    remaining = max(0, req_units_int - donated_count)
                    status_note = f" Request REQ{req.id:04d} remains active for remaining {remaining} unit(s) to be supplied by blood bank or another donor."

                messages.success(request, f"Donation record successfully added for donor {donor_obj.USER.name}! Status updated to DONATED.{status_note}")
            except Exception as e:
                messages.error(request, f"Failed to record donation: {str(e)}")
            return redirect('/myapp/hospital_dashboard/?tab=accepted-donors')

        elif action in ["approve_appointment", "confirm_appointment"] and bb_profile:
            appointment_id = request.POST.get('appointment_id')
            try:
                appt = appointment_table.objects.get(id=appointment_id, BLOOD_BANK=bb_profile)
                appt.status = 'APPROVED'
                appt.save()
                messages.success(request, f"Appointment #{appt.id} for {appt.USER.name} confirmed successfully! Added to blood inventory expected inflow.")
            except Exception as e:
                messages.error(request, f"Failed to confirm appointment: {str(e)}")
            return redirect('/myapp/hospital_dashboard/?tab=appointments')

        elif action == "reject_appointment" and bb_profile:
            appointment_id = request.POST.get('appointment_id')
            try:
                appt = appointment_table.objects.get(id=appointment_id, BLOOD_BANK=bb_profile)
                appt.status = 'REJECTED'
                appt.save()
                messages.info(request, f"Appointment #{appt.id} for {appt.USER.name} rejected.")
            except Exception as e:
                messages.error(request, f"Failed to reject appointment: {str(e)}")
            return redirect('/myapp/hospital_dashboard/?tab=appointments')

        elif action in ["mark_appointment_donated", "mark_donated"] and bb_profile:
            appointment_id = request.POST.get('appointment_id')
            units_param = request.POST.get('units_donated', '350')
            unit_type = request.POST.get('unit_type')
            
            units_to_add, ml_display = convert_to_units(units_param, unit_type)
            if units_to_add > round(750 / 350.0, 2):
                messages.error(request, "Invalid donation volume. A person can donate up to 750 ml only.")
                return redirect('/myapp/hospital_dashboard/?tab=appointments')

            raw_num = re.findall(r'[\d.]+', str(units_param))
            units_str = str(int(float(raw_num[0]))) if (raw_num and float(raw_num[0]).is_integer()) else (raw_num[0] if raw_num else '350')

            try:
                appt = appointment_table.objects.get(id=appointment_id, BLOOD_BANK=bb_profile)
                donor_obj = donor_table.objects.filter(USER=appt.USER).first()
                if not donor_obj:
                    donor_obj = donor_table.objects.filter(LOGIN=appt.USER.LOGIN).first()
                if not donor_obj:
                    pat_profile = patient_table.objects.filter(USER=appt.USER).first() or patient_table.objects.filter(LOGIN=appt.USER.LOGIN).first()
                    bg = pat_profile.blood_group if pat_profile and pat_profile.blood_group else 'O+'
                    donor_obj = donor_table.objects.create(
                        LOGIN=appt.USER.LOGIN,
                        USER=appt.USER,
                        dob=pat_profile.dob if pat_profile and pat_profile.dob else datetime.date(2000, 1, 1),
                        blood_group=bg,
                        address=pat_profile.address if pat_profile and pat_profile.address else (appt.USER.email or 'Kozhikode, Kerala'),
                        eligibility_status='ineligible',
                        last_donation_date=datetime.date.today()
                    )
                donor_bg = donor_obj.blood_group or 'O+'

                # 1. Create donation_history_table record
                donation_history_table.objects.create(
                    DONOR=donor_obj,
                    BLOOD_BANK=bb_profile,
                    HOSPITAL=hospital_profile,
                    donation_date=datetime.date.today(),
                    blood_group=donor_bg,
                    units_donated=units_str,
                    donation_type='Appointment Donation'
                )

                # 2. Update donor status
                donor_obj.last_donation_date = datetime.date.today()
                donor_obj.eligibility_status = 'ineligible'
                donor_obj.save()

                # 3. Increment blood inventory
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group=donor_bg).first()
                if inv_item:
                    try:
                        curr_val = float(inv_item.units_available)
                    except (ValueError, TypeError):
                        curr_val = 0.0
                    inv_item.units_available = format_units(curr_val + units_to_add)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                else:
                    blood_inventory_table.objects.create(
                        BLOOD_BANK=bb_profile,
                        blood_group=donor_bg,
                        units_available=format_units(units_to_add),
                        last_updated=timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    )

                # 4. Mark appointment as COMPLETED
                appt.status = 'COMPLETED'
                appt.save()

                messages.success(request, f"Donation from {appt.USER.name} recorded successfully! {units_to_add} unit(s) ({ml_display}) of {donor_bg} added to hospital blood bank inventory and donor total donation incremented.")
            except Exception as e:
                messages.error(request, f"Failed to record donation: {str(e)}")

            redirect_tab = request.POST.get('redirect_tab', 'appointments')
            if redirect_tab == 'inventory':
                return redirect('/myapp/hospital_dashboard/?tab=inventory')
            return redirect('/myapp/hospital_dashboard/?tab=appointments')

        elif action in ["add_donation", "record_bb_donation"] and bb_profile:
            donor_id = request.POST.get('donor_id')
            blood_group = request.POST.get('blood_group')
            units_str = request.POST.get('units_donated', '1')
            unit_type = request.POST.get('unit_type', 'unit')

            units_to_add, ml_display = convert_to_units(units_str, unit_type)
            if units_to_add > round(750 / 350.0, 2):
                messages.error(request, "Invalid donation volume. A person can donate up to 750 ml only.")
                return redirect('/myapp/hospital_dashboard/?tab=appointments')

            raw_num = re.findall(r'[\d.]+', str(units_str))
            hist_units = str(int(float(raw_num[0]))) if (raw_num and float(raw_num[0]).is_integer()) else (raw_num[0] if raw_num else '1')

            try:
                donor_obj = donor_table.objects.get(id=donor_id)
                bg_val = blood_group or donor_obj.blood_group or 'O+'
                donation_history_table.objects.create(
                    DONOR=donor_obj,
                    BLOOD_BANK=bb_profile,
                    HOSPITAL=hospital_profile,
                    donation_date=datetime.date.today(),
                    blood_group=bg_val,
                    units_donated=hist_units,
                    donation_type='Voluntary Walk-in'
                )

                donor_obj.last_donation_date = datetime.date.today()
                donor_obj.eligibility_status = 'ineligible'
                donor_obj.save()

                # Update inventory
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group=bg_val).first()
                if inv_item:
                    try:
                        current = float(inv_item.units_available)
                    except (ValueError, TypeError):
                        current = 0.0
                    inv_item.units_available = format_units(current + units_to_add)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                else:
                    blood_inventory_table.objects.create(
                        BLOOD_BANK=bb_profile,
                        blood_group=bg_val,
                        units_available=format_units(units_to_add),
                        last_updated=timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    )

                messages.success(request, f"Donation record created for donor {donor_obj.USER.name}. {units_to_add} unit(s) ({ml_display}) of {bg_val} added to hospital blood bank inventory.")
            except Exception as e:
                messages.error(request, f"Failed to record donation: {str(e)}")
            return redirect('/myapp/hospital_dashboard/?tab=appointments')

    # Fetch inventory if has_blood_bank is 'yes'
    hospital_inventory = {}
    hospital_inventory_list = []
    latest_update = "Never"
    if bb_profile:
        inv_qs = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile)
        hospital_inventory = {item.blood_group: item for item in inv_qs}
        try:
            latest_update_val = inv_qs.aggregate(Max('last_updated'))['last_updated__max']
            if latest_update_val:
                latest_update = latest_update_val
        except Exception:
            pass
        
        blood_groups = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
        total_bb_units = 0.0
        low_stock_bb_alerts = 0
        for bg in blood_groups:
            inv_item = hospital_inventory.get(bg)
            units = 0.0
            if inv_item and inv_item.units_available:
                try:
                    units = float(inv_item.units_available)
                except (ValueError, TypeError):
                    units = 0.0
            total_bb_units += units
            is_low = (units < 5)
            if is_low:
                low_stock_bb_alerts += 1
            hospital_inventory_list.append({
                'blood_group': bg,
                'units_available': format_units(units),
                'low_stock': is_low,
                'last_updated': inv_item.last_updated if inv_item else None
            })
    else:
        total_bb_units = 0
        low_stock_bb_alerts = 0

    hospital_loc = hospital_profile.address if (hospital_profile and hospital_profile.address) else (hospital_profile.hospital_name if hospital_profile else 'Kozhikode, Kerala')
    
    requests_q = blood_requests_table.objects.filter(HOSPITAL=hospital_profile).order_by('-id')

    total_requests = requests_q.count()
    pending_count = requests_q.filter(request_status='PENDING').count()
    approved_count = requests_q.filter(request_status='APPROVED').count()
    rejected_count = requests_q.filter(request_status='REJECTED').count()
    completed_count = requests_q.filter(request_status='COMPLETED').count()

    all_requests = list(requests_q)
    all_requests = rank_blood_requests_by_distance(all_requests, hospital_loc)
    view_requests = [r for r in all_requests if r.request_status not in ['APPROVED', 'DISPATCHED']]
    recent_requests = all_requests[:10]
    pending_requests = [r for r in all_requests if r.request_status == 'PENDING']

    for r in all_requests:
        r_units = parse_units_required(r.units_required)
        acc = donor_response_table.objects.filter(
            BLOOD_REQUEST=r,
            response_status__in=['ACCEPTED', 'ASSIGNED']
        ).count()
        r.accepted_donor_count = acc
        r.required_units_count = r_units
        r.shortfall_units = max(0, r_units - acc)
        r.is_low_donor_availability = (acc < r_units)

    nearby_donors = get_nearest_donors(hospital_loc, limit=12)
    nearby_bloodbanks = get_nearest_blood_banks(hospital_loc, limit=6)

    # Calculate today's activity stats
    today_str = datetime.date.today().strftime('%Y-%m-%d')
    new_requests_today = requests_q.filter(created_at__startswith=today_str).count()
    
    # Approved requests count for today (verified or created today)
    approved_requests_today = requests_q.filter(request_status='APPROVED').filter(
        Q(verified_at__startswith=today_str) | Q(created_at__startswith=today_str)
    ).count()
    if approved_requests_today == 0:
        approved_requests_today = requests_q.filter(request_status='APPROVED', created_at=today_str).count()

    fulfilled_today = requests_q.filter(request_status='COMPLETED').count()

    # Accepted donors
    accepted_donors = donor_response_table.objects.filter(BLOOD_REQUEST__HOSPITAL=hospital_profile).exclude(response_status__iexact='pending').order_by('-id')
    today_date = datetime.date.today()
    today_str = today_date.strftime('%Y-%m-%d')
    for resp in accepted_donors:
        if resp.DONOR and resp.DONOR.dob:
            try:
                resp.donor_age = today_date.year - resp.DONOR.dob.year - ((today_date.month, today_date.day) < (resp.DONOR.dob.month, resp.DONOR.dob.day))
            except Exception:
                resp.donor_age = "N/A"
        else:
            resp.donor_age = "N/A"

        # Ensure responded_on displays the date the donor accepted
        if not resp.response_time or resp.response_time == '15 mins':
            if resp.BLOOD_REQUEST and resp.BLOOD_REQUEST.created_at and resp.BLOOD_REQUEST.created_at != '15 mins':
                resp.response_time = str(resp.BLOOD_REQUEST.created_at)
            else:
                resp.response_time = today_str
            try:
                donor_response_table.objects.filter(id=resp.id).update(response_time=resp.response_time)
            except Exception:
                pass
        elif ' ' in str(resp.response_time) and '-' in str(resp.response_time):
            parts = str(resp.response_time).strip().split(' ')
            if len(parts[0]) == 10 and parts[0].count('-') == 2:
                resp.response_time = parts[0]

    pending_assignment_count = accepted_donors.filter(response_status='ACCEPTED').count()
    assigned_donors_count = accepted_donors.filter(response_status='ASSIGNED').count()
    donated_donors_count = accepted_donors.filter(response_status='DONATED').count()

    for resp in accepted_donors:
        resp.donation_record = donation_history_table.objects.filter(DONOR=resp.DONOR, BLOOD_REQUEST=resp.BLOOD_REQUEST).order_by('-id').first()
        d_code = f"DONOR{resp.DONOR.id:03d}"
        resp.transfusion_record = transfusion_table.objects.filter(
            BLOOD_REQUEST=resp.BLOOD_REQUEST
        ).filter(
            Q(donor_id__in=[d_code, str(resp.DONOR.id), resp.DONOR.USER.name, resp.DONOR.LOGIN.username]) |
            Q(clinical_notes__icontains=resp.DONOR.USER.name)
        ).order_by('-id').first()

    # Transfusion Records - eligible includes APPROVED and DISPATCHED (fulfilled by blood bank)
    transfusion_eligible = list(requests_q.filter(request_status__in=['APPROVED', 'DISPATCHED']))
    for req_item in transfusion_eligible:
        req_units_int = parse_units_required(req_item.units_required)
        acc_responses = list(donor_response_table.objects.filter(
            BLOOD_REQUEST=req_item,
            response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']
        ).select_related('DONOR', 'DONOR__USER'))
        acc = len(acc_responses)
        req_item.accepted_donor_count = acc
        req_item.accepted_donors_list = acc_responses
        req_item.required_units_count = req_units_int
        req_item.shortfall_units = max(0, req_units_int - acc)
        req_item.is_low_donor_availability = (acc < req_units_int)

        req_item.is_blood_bank_fulfilled = (
            req_item.request_status == 'DISPATCHED' or
            blood_allocation_table.objects.filter(BLOOD_REQUEST=req_item, BLOOD_BANK__isnull=False).exists()
        )
        tx_drafts = list(transfusion_table.objects.filter(BLOOD_REQUEST=req_item).order_by('id'))

        # Ensure any accepted/assigned/donated donor is included in transfusion drafts line by line
        for resp in acc_responses:
            d_code = f"DONOR{resp.DONOR.id:03d}"
            has_tx = any(
                tx.donor_id in [d_code, str(resp.DONOR.id), resp.DONOR.USER.name, resp.DONOR.LOGIN.username] or
                (resp.DONOR.USER.name in tx.clinical_notes)
                for tx in tx_drafts
            )
            if not has_tx:
                staff_display = hospital_profile.hospital_name or hospital_profile.contact_person or 'Hospital Medical Staff'
                notes_display = f"Draft: Accepted Donor {resp.DONOR.USER.name} ({resp.DONOR.blood_group}) for transfusion."
                new_tx = transfusion_table.objects.create(
                    BLOOD_REQUEST=req_item,
                    donor_id=d_code,
                    blood_bag_id=f"BAG-{resp.DONOR.id:03d}-{req_item.id:04d}",
                    quantity="1 Unit",
                    transfusion_date=datetime.date.today(),
                    staff_name=staff_display,
                    clinical_notes=notes_display
                )
                tx_drafts.append(new_tx)

        for tx in tx_drafts:
            tx.is_draft = (tx.BLOOD_REQUEST.request_status != 'COMPLETED') and (tx.clinical_notes.startswith('Draft') or ('draft' in tx.clinical_notes.lower()))
            d_obj = get_donor_from_identifier(tx.donor_id)
            if not d_obj and tx.clinical_notes:
                for resp in acc_responses:
                    if resp.DONOR.USER.name in tx.clinical_notes:
                        d_obj = resp.DONOR
                        break
            if d_obj:
                tx.donor_name = d_obj.USER.name
                tx.donor_code = f"DONOR{d_obj.id:03d}"
                tx.is_donor = True
                tx.is_bb = False
            elif tx.donor_id.startswith('BB-') or tx.blood_bag_id.startswith('BB-BAG-'):
                alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=req_item).first()
                tx.donor_name = alloc.BLOOD_BANK.blood_bank_name if (alloc and alloc.BLOOD_BANK) else "Blood Bank"
                tx.donor_code = tx.donor_id
                tx.is_donor = False
                tx.is_bb = True
            else:
                tx.donor_name = tx.donor_id
                tx.donor_code = tx.donor_id
                tx.is_donor = True
                tx.is_bb = False

        # Ensure donors appear first, and blood bank units appear under them (line by line)
        tx_drafts = sorted(tx_drafts, key=lambda tx: 1 if getattr(tx, 'is_bb', False) or tx.donor_id.startswith('BB-') or tx.blood_bag_id.startswith('BB-BAG-') else 0)
        req_item.draft_transfusions = tx_drafts
        req_item.has_drafts = len(tx_drafts) > 0

        if bb_profile:
            bb_item = hospital_inventory.get(req_item.blood_group)
            avail_bb_stock = 0.0
            if bb_item and bb_item.units_available:
                try:
                    avail_bb_stock = float(bb_item.units_available)
                except (ValueError, TypeError):
                    avail_bb_stock = 0.0
            existing_allocs = blood_allocation_table.objects.filter(
                BLOOD_REQUEST=req_item,
                status__in=['RESERVED', 'USED']
            )
            allocated_bb = sum(a.units_allocated for a in existing_allocs)
            assigned_count = donor_response_table.objects.filter(
                BLOOD_REQUEST=req_item,
                response_status__in=['ASSIGNED', 'DONATED']
            ).count()
            rem = max(0.0, req_units_int - assigned_count - allocated_bb)
            req_item.bb_stock = format_units(avail_bb_stock)
            req_item.bb_stock_float = avail_bb_stock
            req_item.remaining_units = format_units(rem)
            req_item.remaining_units_float = rem
            req_item.bb_can_supply = (avail_bb_stock > 0 and rem > 0)

    low_donor_requests_count = sum(1 for r in transfusion_eligible if r.is_low_donor_availability and not r.is_blood_bank_fulfilled)

    transfusion_records = list(transfusion_table.objects.filter(BLOOD_REQUEST__HOSPITAL=hospital_profile).order_by('-id'))
    for tx in transfusion_records:
        is_bb = (
            tx.donor_id.startswith('BB-') or
            tx.blood_bag_id.startswith('BB-BAG-') or
            blood_allocation_table.objects.filter(BLOOD_REQUEST=tx.BLOOD_REQUEST, BLOOD_BANK__isnull=False).exists()
        )
        tx.is_blood_bank_fulfilled = is_bb
        can_return = (
            is_bb and
            (tx.BLOOD_REQUEST.request_status in ['DISPATCHED', 'APPROVED'] or
             blood_allocation_table.objects.filter(BLOOD_REQUEST=tx.BLOOD_REQUEST, status='RESERVED').exists())
        )
        tx.can_return_to_bb = can_return

        # Enrich donor display name, blood group, and type
        d_obj = get_donor_from_identifier(tx.donor_id)
        if not d_obj and tx.BLOOD_REQUEST:
            for resp in tx.BLOOD_REQUEST.donor_response_table_set.all():
                if resp.DONOR and (resp.DONOR.USER.name in tx.clinical_notes or f"DONOR{resp.DONOR.id:03d}" in tx.donor_id):
                    d_obj = resp.DONOR
                    break
        if d_obj:
            tx.donor_display_name = d_obj.USER.name
            tx.donor_blood_group = d_obj.blood_group
            tx.is_donor = True
        elif is_bb:
            alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=tx.BLOOD_REQUEST).first()
            tx.donor_display_name = alloc.BLOOD_BANK.blood_bank_name if (alloc and alloc.BLOOD_BANK) else "Blood Bank"
            tx.donor_blood_group = tx.BLOOD_REQUEST.blood_group if tx.BLOOD_REQUEST else "N/A"
            tx.is_donor = False
        else:
            tx.donor_display_name = tx.donor_id
            tx.donor_blood_group = tx.BLOOD_REQUEST.blood_group if tx.BLOOD_REQUEST else "N/A"
            tx.is_donor = True

        is_donated_donor = False
        if d_obj and tx.BLOOD_REQUEST:
            is_donated_donor = donor_response_table.objects.filter(
                BLOOD_REQUEST=tx.BLOOD_REQUEST, DONOR=d_obj, response_status='DONATED'
            ).exists() or donation_history_table.objects.filter(
                DONOR=d_obj, BLOOD_REQUEST=tx.BLOOD_REQUEST
            ).exists()

        is_draft = (tx.BLOOD_REQUEST.request_status != 'COMPLETED') and not is_donated_donor and (tx.clinical_notes.startswith('Draft') or ('draft' in tx.clinical_notes.lower()))
        tx.is_draft = is_draft

    # Emergency requests (Request History)
    emergency_requests = requests_q.filter(emergency='yes').order_by('-id')

    # Notifications
    notifications = []
    
    # Fetch all approved emergency requests created by other hospitals
    hospital_emergencies = blood_requests_table.objects.filter(
        emergency='yes',
        request_status='APPROVED',
        PATIENT__LOGIN__username='hospital_emergency'
    ).exclude(HOSPITAL=hospital_profile).order_by('-id')

    for req in hospital_emergencies:
        notifications.append({
            'title': '🚨 Hospital Emergency Request',
            'message': f"Emergency: {req.blood_group} blood ({req.units_required} units) required at {req.HOSPITAL.hospital_name}.",
            'time': f"Published on {req.created_at}",
            'icon': 'bi-exclamation-triangle-fill',
            'class': 'bg-red-light',
            'is_emergency': True
        })
        
    # Notify hospital when a request is pending verification
    for req in pending_requests:
        notifications.append({
            'title': 'New Request Awaiting Verification',
            'message': f"Request REQ{req.id:04d} for {req.blood_group} ({req.units_required}) requires your review.",
            'time': f"Received on {req.created_at}",
            'icon': 'bi-shield-exclamation',
            'class': 'bg-blue-light'
        })
        
    # Notify hospital when a donor accepts a request
    for resp in accepted_donors[:10]:
        notifications.append({
            'title': 'Donor Accepted Request',
            'message': f"Donor {resp.DONOR.USER.name} accepted request REQ{resp.BLOOD_REQUEST.id:04d} ({resp.BLOOD_REQUEST.blood_group}).",
            'time': f"Accepted",
            'icon': 'bi-check-circle-fill',
            'class': 'bg-green-light'
        })

    # Appointments for Hospital Blood Bank
    incoming_appointments = []
    confirmed_appointments = []
    pending_appointments = []
    if bb_profile:
        incoming_appointments = list(appointment_table.objects.filter(BLOOD_BANK=bb_profile).order_by('-appointment_date', '-id'))
        confirmed_appointments = [a for a in incoming_appointments if a.status == 'APPROVED']
        pending_appointments = [a for a in incoming_appointments if a.status == 'PENDING']
        for appt in incoming_appointments:
            d = donor_table.objects.filter(USER=appt.USER).first()
            if not d:
                d = donor_table.objects.filter(LOGIN=appt.USER.LOGIN).first()
            appt.donor_blood_group = d.blood_group if d else "N/A"

        for appt in incoming_appointments[:10]:
            if appt.status == 'PENDING':
                notifications.append({
                    'title': '📅 New Appointment Request',
                    'message': f"Voluntary donor {appt.USER.name} requested an appointment on {appt.appointment_date} ({appt.time_slot}) for {appt.purpose}. Review and confirm slot in Appointments.",
                    'time': f"{appt.appointment_date} {appt.time_slot}",
                    'icon': 'bi-calendar-plus-fill',
                    'class': 'bg-blue-light',
                    'is_emergency': False
                })
            elif appt.status == 'APPROVED':
                notifications.append({
                    'title': '✅ Appointment Confirmed (Inventory Expected Inflow)',
                    'message': f"Appointment #{appt.id} for {appt.USER.name} ({appt.donor_blood_group}) on {appt.appointment_date} ({appt.time_slot}) is confirmed. Expected blood inventory intake.",
                    'time': f"{appt.appointment_date}",
                    'icon': 'bi-check-circle-fill',
                    'class': 'bg-green-light',
                    'is_emergency': False
                })
            elif appt.status in ['COMPLETED', 'DONATED']:
                notifications.append({
                    'title': '🩸 Appointment Donation Completed',
                    'message': f"Appointment #{appt.id} donation completed by {appt.USER.name} ({appt.donor_blood_group}). 1 unit added to blood inventory and donor total donation incremented.",
                    'time': f"{appt.appointment_date}",
                    'icon': 'bi-droplet-fill',
                    'class': 'bg-green-light',
                    'is_emergency': False
                })

    # Blood Bank Supply Requests and Active Dispatches
    bb_pending_requests = []
    bb_active_allocations = []
    bb_donations = []
    total_bb_donated_units = 0.0
    total_bb_donated_units_fmt = "0"
    total_bb_inflow_units = 0.0
    total_bb_inflow_units_fmt = "0"
    total_bb_supplied_units = 0.0
    total_bb_supplied_units_fmt = "0"
    all_donors = []
    if bb_profile:
        # All donations credited to this hospital blood bank inventory or supplies fulfilled for this hospital
        bb_donations = list(donation_history_table.objects.filter(
            Q(BLOOD_BANK=bb_profile) | Q(HOSPITAL=hospital_profile, BLOOD_BANK__isnull=False)
        ).distinct().order_by('-donation_date', '-id'))

        for don in bb_donations:
            u_val, _ = convert_to_units(don.units_donated)
            fmt = format_units(u_val)
            unit_label = "Unit" if fmt == "1" else "Units"
            don.display_units = f"{fmt} {unit_label}"
            don.units_float = u_val
            if don.donation_type == 'Blood Bank Supply':
                total_bb_supplied_units += u_val
            else:
                total_bb_inflow_units += u_val
            total_bb_donated_units += u_val

        total_bb_donated_units_fmt = format_units(total_bb_donated_units)
        total_bb_inflow_units_fmt = format_units(total_bb_inflow_units)
        total_bb_supplied_units_fmt = format_units(total_bb_supplied_units)
        all_donors = list(donor_table.objects.filter(USER__status='active').order_by('USER__name'))
        if not all_donors:
            all_donors = list(donor_table.objects.all().order_by('id'))

        # Fetch approved requests awaiting fulfillment
        bb_pending_requests = list(blood_requests_table.objects.filter(request_status='APPROVED').order_by('-id'))
        bb_pending_requests = rank_blood_requests_by_distance(bb_pending_requests, hospital_loc)
        # Prioritize requests from this hospital first, then nearest hospitals
        bb_pending_requests.sort(key=lambda r: (0 if r.HOSPITAL_id == hospital_profile.id else 1))

        for req in bb_pending_requests:
            req_units_float = parse_units_required(req.units_required)
            accepted_count = donor_response_table.objects.filter(
                BLOOD_REQUEST=req,
                response_status__in=['ACCEPTED', 'ASSIGNED']
            ).count()
            compatible_count = donor_table.objects.filter(
                blood_group=req.blood_group,
                eligibility_status='eligible'
            ).count()

            bb_item = hospital_inventory.get(req.blood_group)
            avail_bb_stock = 0.0
            if bb_item and bb_item.units_available:
                try:
                    avail_bb_stock = float(bb_item.units_available)
                except (ValueError, TypeError):
                    avail_bb_stock = 0.0

            assigned_count = donor_response_table.objects.filter(
                BLOOD_REQUEST=req,
                response_status__in=['ASSIGNED', 'DONATED']
            ).count()
            existing_allocs = blood_allocation_table.objects.filter(
                BLOOD_REQUEST=req,
                status__in=['RESERVED', 'USED']
            )
            allocated_bb = sum(a.units_allocated for a in existing_allocs)
            remaining_units = max(0.0, req_units_float - assigned_count - allocated_bb)

            req.accepted_donor_count = accepted_count
            req.assigned_donor_count = assigned_count
            req.allocated_bb_units = allocated_bb
            req.remaining_units = format_units(remaining_units)
            req.remaining_units_float = remaining_units
            req.is_fully_assigned = (remaining_units <= 0)
            req.required_units_count = int(req_units_float) if req_units_float.is_integer() else round(req_units_float, 2)
            req.shortfall_units = format_units(max(0, req_units_float - accepted_count))
            req.compatible_donor_count = compatible_count
            req.bb_stock = format_units(avail_bb_stock)
            req.bb_stock_float = avail_bb_stock
            req.bb_can_supply = (avail_bb_stock >= remaining_units and avail_bb_stock > 0 and remaining_units > 0)
            req.is_low_donor_availability = (accepted_count < req_units_float) or (compatible_count < req_units_float)
            req.is_own_hospital = (req.HOSPITAL_id == hospital_profile.id)

        bb_active_allocations = list(blood_allocation_table.objects.filter(BLOOD_BANK=bb_profile, status='RESERVED').order_by('-id'))

    # Hospitals list for emergency dropdown
    hospitals = hospitl_table.objects.all()

    context = {
        'profile': hospital_profile,
        'user_table': hospital_profile.USER,
        'total_requests': total_requests,
        'pending_count': pending_count,
        'approved_count': approved_count,
        'rejected_count': rejected_count,
        'completed_count': completed_count,
        'recent_requests': recent_requests,
        'all_requests': all_requests,
        'view_requests': view_requests,
        'new_requests_today': new_requests_today,
        'approved_requests_today': approved_requests_today,
        'fulfilled_today': fulfilled_today,
        'donors_accepted': accepted_donors.count(),
        
        'pending_requests': pending_requests,
        'accepted_donors_list': accepted_donors,
        'pending_assignment_count': pending_assignment_count,
        'assigned_donors_count': assigned_donors_count,
        'donated_donors_count': donated_donors_count,
        'transfusion_eligible': transfusion_eligible,
        'transfusion_records': transfusion_records,
        'low_donor_requests_count': low_donor_requests_count,
        'emergency_requests': emergency_requests,
        'hospitals': hospitals,
        'notifications': notifications,
        'role': 'hospital',
        'hospital_inventory': hospital_inventory,
        'hospital_inventory_list': hospital_inventory_list,
        'total_bb_units': total_bb_units,
        'low_stock_bb_alerts': low_stock_bb_alerts,
        'latest_update': latest_update,
        'nearby_donors': nearby_donors,
        'nearby_bloodbanks': nearby_bloodbanks,
        'user_location': hospital_loc,
        'bb_profile': bb_profile,
        'bb_pending_requests': bb_pending_requests,
        'bb_active_allocations': bb_active_allocations,
        'incoming_appointments': incoming_appointments,
        'confirmed_appointments': confirmed_appointments,
        'pending_appointments': pending_appointments,
        'bb_donations': bb_donations,
        'total_bb_donated_units': total_bb_donated_units,
        'total_bb_donated_units_fmt': total_bb_donated_units_fmt,
        'total_bb_inflow_units': total_bb_inflow_units,
        'total_bb_inflow_units_fmt': total_bb_inflow_units_fmt,
        'total_bb_supplied_units': total_bb_supplied_units,
        'total_bb_supplied_units_fmt': total_bb_supplied_units_fmt,
        'all_donors': all_donors,
    }
    return render(request, 'hospital/dashboard.html', context)


def hospital_approve_request(request):
    if not request.user.is_authenticated:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
            return JsonResponse({'status': 'error', 'message': 'Authentication required.'}, status=401)
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        request_id = request.POST.get('request_id')
        remarks = request.POST.get('remarks', '')
        try:
            req = blood_requests_table.objects.get(id=request_id)
            req.request_status = 'APPROVED'
            req.verified_at = datetime.date.today().strftime('%Y-%m-%d')
            if remarks:
                req.description = f"{req.description} | Hospital Remarks: {remarks}"
            req.save()
            messages.success(request, f"Request REQ{req.id:04d} approved! It has been verified and broadcasted to donors.")
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({
                    'status': 'success',
                    'message': f"Request REQ{req.id:04d} approved and broadcasted to donors!",
                    'request_id': req.id,
                    'request_status': 'APPROVED',
                    'verified_at': req.verified_at
                })
        except Exception as e:
            messages.error(request, "Failed to approve request.")
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax'):
                return JsonResponse({'status': 'error', 'message': str(e)}, status=400)

    return redirect('/myapp/hospital_dashboard/')


def api_track_request_status(request, request_id):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Unauthorized'}, status=401)
    try:
        req = blood_requests_table.objects.select_related('HOSPITAL', 'PATIENT').get(id=request_id)
        accepted_qs = donor_response_table.objects.filter(
            BLOOD_REQUEST=req,
            response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']
        ).select_related('DONOR', 'DONOR__USER').order_by('-id')

        donors_list = []
        for resp in accepted_qs:
            donors_list.append({
                'name': resp.DONOR.USER.name if resp.DONOR and resp.DONOR.USER else 'Anonymous Donor',
                'phone': str(resp.DONOR.USER.phone) if resp.DONOR and resp.DONOR.USER else '',
                'response_status': resp.response_status
            })

        st = (req.request_status or '').strip().upper()
        is_verified = st in ['APPROVED', 'COMPLETED', 'ACTIVE', 'PUBLISHED', 'DISPATCHED']

        return JsonResponse({
            'status': 'success',
            'id': req.id,
            'request_status': st,
            'is_verified': is_verified,
            'hospital_name': req.HOSPITAL.hospital_name if req.HOSPITAL else '',
            'blood_group': req.blood_group,
            'units_required': req.units_required,
            'created_at': req.created_at,
            'verified_at': req.verified_at or '',
            'accepted_count': accepted_qs.count(),
            'donors': donors_list,
            'description': req.description
        })
    except blood_requests_table.DoesNotExist:
        return JsonResponse({'error': 'Request not found'}, status=404)


def hospital_reject_request(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        request_id = request.POST.get('request_id')
        remarks = request.POST.get('remarks', '')
        try:
            req = blood_requests_table.objects.get(id=request_id)
            req.request_status = 'REJECTED'
            req.verified_at = datetime.date.today().strftime('%Y-%m-%d')
            if remarks:
                req.description = f"{req.description} | Hospital Remarks: {remarks}"
            req.save()
            messages.success(request, "Request rejected successfully.")
        except Exception as e:
            messages.error(request, "Failed to reject request.")

    return redirect('/myapp/hospital_dashboard/')


def hospital_create_emergency(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        patient_name = request.POST.get('patient_name')
        age = request.POST.get('age')
        blood_group = request.POST.get('blood_group')
        units_required = request.POST.get('units_required')
        hospital_id = request.POST.get('hospital')
        location = request.POST.get('location')
        description = request.POST.get('description')
        document = request.FILES.get('document')

        # Find or create emergency patient placeholder
        try:
            emergency_user, created = User.objects.get_or_create(
                username='hospital_emergency',
                defaults={'email': 'hospital_emergency@lifedrop.org'}
            )
            if created:
                emergency_user.set_password('lifedrop_emergency')
                emergency_user.save()
                group, _ = Group.objects.get_or_create(name='patient')
                emergency_user.groups.add(group)
                
                u_tab = user_table.objects.create(
                    LOGIN=emergency_user,
                    name='Hospital Emergency Placeholder',
                    email='hospital_emergency@lifedrop.org',
                    phone=0,
                    role='patient',
                    status='active',
                    created_at=datetime.date.today()
                )
                patient_profile = patient_table.objects.create(
                    LOGIN=emergency_user,
                    USER=u_tab,
                    name='Hospital Emergency Placeholder',
                    dob=datetime.date(2000, 1, 1),
                    blood_group='O+',
                    address='System',
                    is_first_login=False
                )
            else:
                patient_profile = patient_table.objects.get(LOGIN=emergency_user)
        except Exception as e:
            messages.error(request, "Error creating emergency placeholder patient profile.")
            return redirect('/myapp/hospital_dashboard/')

        try:
            hospital_obj = hospitl_table.objects.get(id=hospital_id)
        except Exception:
            messages.error(request, "Selected hospital is invalid.")
            return redirect('/myapp/hospital_dashboard/')

        # Create emergency request
        parsed_age = None
        if age:
            try:
                parsed_age = int(age)
                if parsed_age < 1 or parsed_age > 150:
                    messages.error(request, "Patient age must be between 1 and 150 years.")
                    return redirect('/myapp/hospital_dashboard/')
            except ValueError:
                messages.error(request, "Invalid age provided.")
                return redirect('/myapp/hospital_dashboard/')

        try:
            required_date_str = request.POST.get('required_date')
            if required_date_str:
                try:
                    req_date = datetime.datetime.strptime(required_date_str, "%Y-%m-%d").date()
                except Exception:
                    req_date = datetime.date.today()
            else:
                req_date = datetime.date.today()

            req = blood_requests_table.objects.create(
                PATIENT=patient_profile,
                HOSPITAL=hospital_obj,
                blood_group=blood_group,
                units_required=units_required,
                location=location,
                description=description,
                request_status='APPROVED',
                emergency='yes',
                created_at=datetime.date.today().strftime('%Y-%m-%d'),
                verified_at=datetime.date.today().strftime('%Y-%m-%d'),
                patient_name=patient_name,
                age=parsed_age,
                required_date=req_date,
                document=document
            )
            messages.success(request, "Emergency request created and published successfully!")
        except Exception as e:
            messages.error(request, "Failed to create emergency request.")

    return redirect('/myapp/hospital_dashboard/')


def ensure_blood_bank_donor(bb_profile):
    """
    Ensures a facility/internal donor profile exists for a blood bank so that
    supply blood records can be represented in donation_history_table (which requires DONOR foreign key).
    """
    if not bb_profile:
        return None
    username = f"bb_facility_donor_{bb_profile.id}"
    user_obj = User.objects.filter(username=username).first()
    if not user_obj:
        user_obj = User.objects.create(
            username=username,
            email=bb_profile.email or f"bb_{bb_profile.id}@facility.local",
            is_active=False
        )
        user_obj.set_unusable_password()
        user_obj.save()

    u_entry = user_table.objects.filter(LOGIN=user_obj).first()
    if not u_entry:
        u_entry = user_table.objects.create(
            LOGIN=user_obj,
            name=bb_profile.blood_bank_name,
            email=bb_profile.email or f"bb_{bb_profile.id}@facility.local",
            phone=bb_profile.phone if bb_profile.phone else 9999999999,
            role='bloodbank',
            status='active',
            created_at=datetime.date.today()
        )
    else:
        if u_entry.name != bb_profile.blood_bank_name:
            u_entry.name = bb_profile.blood_bank_name
            u_entry.save(update_fields=['name'])

    d_entry = donor_table.objects.filter(LOGIN=user_obj).first()
    if not d_entry:
        d_entry = donor_table.objects.create(
            LOGIN=user_obj,
            USER=u_entry,
            dob=datetime.date(2000, 1, 1),
            blood_group='All',
            address=bb_profile.address or 'Central Inventory',
            last_donation_date=datetime.date.today(),
            eligibility_status='eligible'
        )
    return d_entry


def finalize_fulfilled_blood_request(req):
    """
    Called whenever a blood request is marked as COMPLETED / fulfilled by a hospital.
    Finds any blood allocations from blood banks (RESERVED or USED) for this request.
    Marks them USED and creates/updates a 'Blood Bank Supply' donation record in donation_history_table
    so that the supply blood donation record appears in Blood Inventory Donation Details.
    """
    if not req:
        return

    allocations = list(blood_allocation_table.objects.filter(BLOOD_REQUEST=req))
    processed_bb_ids = set()

    for alloc in allocations:
        if alloc.status == 'RESERVED':
            alloc.status = 'USED'
            alloc.notes = 'Blood confirmed used and transfused to patient.'
            alloc.save(update_fields=['status', 'notes'])

        bb = alloc.BLOOD_BANK
        if bb and alloc.status == 'USED':
            processed_bb_ids.add(bb.id)
            facility_donor = ensure_blood_bank_donor(bb)
            if facility_donor:
                u_donated = str(alloc.units_allocated or '1')
                existing = donation_history_table.objects.filter(
                    BLOOD_REQUEST=req,
                    BLOOD_BANK=bb,
                    donation_type='Blood Bank Supply'
                ).first()
                if not existing:
                    donation_history_table.objects.create(
                        DONOR=facility_donor,
                        BLOOD_BANK=bb,
                        HOSPITAL=req.HOSPITAL,
                        BLOOD_REQUEST=req,
                        donation_date=datetime.date.today(),
                        blood_group=alloc.blood_group or req.blood_group,
                        units_donated=u_donated,
                        donation_type='Blood Bank Supply'
                    )
                else:
                    if str(existing.units_donated) != u_donated:
                        existing.units_donated = u_donated
                        existing.save(update_fields=['units_donated'])

    # Also handle draft transfusions with BB- donor prefix if no allocation was linked
    bb_transfusions = transfusion_table.objects.filter(
        BLOOD_REQUEST=req,
        donor_id__startswith='BB-'
    )
    for tx in bb_transfusions:
        try:
            bb_id_str = tx.donor_id.replace('BB-', '').strip()
            bb_id = int(bb_id_str)
            if bb_id not in processed_bb_ids:
                bb = blood_banks_table.objects.filter(id=bb_id).first()
                if bb:
                    processed_bb_ids.add(bb.id)
                    facility_donor = ensure_blood_bank_donor(bb)
                    if facility_donor:
                        count_units = str(bb_transfusions.filter(donor_id=tx.donor_id).count() or '1')
                        existing = donation_history_table.objects.filter(
                            BLOOD_REQUEST=req,
                            BLOOD_BANK=bb,
                            donation_type='Blood Bank Supply'
                        ).first()
                        if not existing:
                            donation_history_table.objects.create(
                                DONOR=facility_donor,
                                BLOOD_BANK=bb,
                                HOSPITAL=req.HOSPITAL,
                                BLOOD_REQUEST=req,
                                donation_date=datetime.date.today(),
                                blood_group=req.blood_group,
                                units_donated=count_units,
                                donation_type='Blood Bank Supply'
                            )
        except Exception:
            pass


def record_donations_for_request(req, valid_rows=None):
    """
    When transaction/transfusion records are recorded for a blood request:
    Identify all respective donors:
    1) Donors who accepted or were assigned to this blood request (via donor_response_table).
    2) Donors referenced in the transfusion rows (valid_rows) by ID, code, username, phone, or name.

    For each respective donor:
    - Record a completed donation entry in donation_history_table (if not already recorded).
    - Increment the donor's total donation count via donation_history_table.
    - Update donor's last_donation_date to today and eligibility_status to 'ineligible'.
    - Update donor_response_table status to 'DONATED'.

    Returns a list of updated donor_table instances.
    """
    respective_donors = {}  # donor.id -> (donor_obj, units_donated)

    # 1. Collect from accepted / assigned responses for this request
    accepted_responses = donor_response_table.objects.filter(
        BLOOD_REQUEST=req,
        response_status__in=['ACCEPTED', 'ASSIGNED', 'DONATED']
    ).select_related('DONOR', 'DONOR__USER')

    for resp in accepted_responses:
        if resp.DONOR:
            respective_donors[resp.DONOR.id] = (resp.DONOR, '1')

    # 2. Collect from transfusion valid_rows
    if valid_rows:
        for d_id, b_id, qty in valid_rows:
            d_obj = get_donor_from_identifier(d_id)
            if d_obj:
                qty_val = str(qty).strip() if qty else '1'
                respective_donors[d_obj.id] = (d_obj, qty_val)

    # 3. Determine if any blood bank was linked via allocation
    linked_bb = None
    alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=req).first()
    if alloc and alloc.BLOOD_BANK:
        linked_bb = alloc.BLOOD_BANK

    updated_donors = []
    today = datetime.date.today()
    now_str = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')

    for donor_obj, units_str in respective_donors.values():
        # A. Create or get donation_history_table record
        donation_rec, created = donation_history_table.objects.get_or_create(
            DONOR=donor_obj,
            BLOOD_REQUEST=req,
            defaults={
                'HOSPITAL': req.HOSPITAL,
                'BLOOD_BANK': linked_bb,
                'donation_date': today,
                'blood_group': donor_obj.blood_group or req.blood_group,
                'units_donated': units_str or '1',
                'donation_type': 'Whole Blood'
            }
        )
        if not created and units_str and units_str != '1':
            donation_rec.units_donated = units_str
            donation_rec.save()

        # B. Update donor profile last donation date & eligibility status
        donor_obj.last_donation_date = today
        donor_obj.eligibility_status = 'ineligible'
        donor_obj.save()

        # C. Update response status to DONATED
        resp_entry, r_created = donor_response_table.objects.get_or_create(
            BLOOD_REQUEST=req,
            DONOR=donor_obj,
            defaults={
                'response_status': 'DONATED',
                'response_time': now_str
            }
        )
        if not r_created:
            resp_entry.response_status = 'DONATED'
            resp_entry.response_time = now_str
            resp_entry.save()

        updated_donors.append(donor_obj)

    finalize_fulfilled_blood_request(req)

    return updated_donors


def hospital_save_transfusion(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        request_id = request.POST.get('request_id')
        donor_ids = request.POST.getlist('donor_id')
        blood_bag_ids = request.POST.getlist('blood_bag_id')
        quantities = request.POST.getlist('quantity')
        staff_name = request.POST.get('staff_name')
        clinical_notes = request.POST.get('clinical_notes')
        action_type = request.POST.get('action_type', 'fulfill')

        try:
            req = blood_requests_table.objects.get(id=request_id)
            from myapp.models import transfusion_table
            
            existing_txs = list(transfusion_table.objects.filter(BLOOD_REQUEST=req).order_by('id'))
            valid_rows = []
            for donor_id, blood_bag_id, quantity in zip(donor_ids, blood_bag_ids, quantities):
                if donor_id and donor_id.strip() and blood_bag_id and blood_bag_id.strip() and quantity and quantity.strip():
                    valid_rows.append((donor_id.strip(), blood_bag_id.strip(), quantity.strip()))
            
            saved_count = len(valid_rows)

            if action_type == 'save':
                draft_notes = clinical_notes.strip() if clinical_notes else 'Draft transfusion details'
                if not draft_notes.lower().startswith('draft'):
                    draft_notes = f"Draft: {draft_notes}"

                if existing_txs:
                    for i, (d_id, b_id, qty) in enumerate(valid_rows):
                        if i < len(existing_txs):
                            tx = existing_txs[i]
                            tx.donor_id = d_id
                            tx.blood_bag_id = b_id
                            tx.quantity = qty
                            tx.transfusion_date = datetime.date.today()
                            tx.staff_name = staff_name if staff_name else 'Hospital Staff'
                            tx.clinical_notes = draft_notes
                            tx.save()
                        else:
                            transfusion_table.objects.create(
                                BLOOD_REQUEST=req,
                                donor_id=d_id,
                                blood_bag_id=b_id,
                                quantity=qty,
                                transfusion_date=datetime.date.today(),
                                staff_name=staff_name if staff_name else 'Hospital Staff',
                                clinical_notes=draft_notes
                            )
                    if len(valid_rows) < len(existing_txs):
                        for tx in existing_txs[len(valid_rows):]:
                            tx.delete()
                else:
                    for d_id, b_id, qty in valid_rows:
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=d_id,
                            blood_bag_id=b_id,
                            quantity=qty,
                            transfusion_date=datetime.date.today(),
                            staff_name=staff_name if staff_name else 'Hospital Staff',
                            clinical_notes=draft_notes
                        )

                if saved_count > 0:
                    updated_donors = record_donations_for_request(req, valid_rows)
                    donor_note = f" Respective donors received a message of donated and their total donations were incremented." if updated_donors else ""
                    messages.success(request, f"Transfusion details saved as draft for {saved_count} unit(s). Request REQ{req.id:04d} remains active.{donor_note}")
                else:
                    messages.error(request, "Failed to save transfusion draft: At least one donor record is required.")
            else:
                # Fulfill request
                final_notes = clinical_notes.strip() if clinical_notes else ''
                if final_notes.lower().startswith('draft:'):
                    final_notes = final_notes[6:].strip()
                elif final_notes.lower().startswith('draft'):
                    final_notes = final_notes[5:].strip()
                if not final_notes:
                    final_notes = 'Transfusion completed successfully.'

                if existing_txs:
                    if valid_rows:
                        for i, (d_id, b_id, qty) in enumerate(valid_rows):
                            if i < len(existing_txs):
                                tx = existing_txs[i]
                                tx.donor_id = d_id
                                tx.blood_bag_id = b_id
                                tx.quantity = qty
                                tx.transfusion_date = datetime.date.today()
                                tx.staff_name = staff_name if staff_name else 'Hospital Staff'
                                tx.clinical_notes = final_notes
                                tx.save()
                            else:
                                transfusion_table.objects.create(
                                    BLOOD_REQUEST=req,
                                    donor_id=d_id,
                                    blood_bag_id=b_id,
                                    quantity=qty,
                                    transfusion_date=datetime.date.today(),
                                    staff_name=staff_name if staff_name else 'Hospital Staff',
                                    clinical_notes=final_notes
                                )
                        if len(valid_rows) < len(existing_txs):
                            for tx in existing_txs[len(valid_rows):]:
                                tx.delete()
                    else:
                        for tx in existing_txs:
                            tx_notes = tx.clinical_notes or ''
                            if tx_notes.lower().startswith('draft:'):
                                tx_notes = tx_notes[6:].strip()
                            elif tx_notes.lower().startswith('draft'):
                                tx_notes = tx_notes[5:].strip()
                            tx.clinical_notes = tx_notes if tx_notes else final_notes
                            if staff_name:
                                tx.staff_name = staff_name
                            tx.transfusion_date = datetime.date.today()
                            tx.save()
                        saved_count = len(existing_txs)
                else:
                    if valid_rows:
                        for d_id, b_id, qty in valid_rows:
                            transfusion_table.objects.create(
                                BLOOD_REQUEST=req,
                                donor_id=d_id,
                                blood_bag_id=b_id,
                                quantity=qty,
                                transfusion_date=datetime.date.today(),
                                staff_name=staff_name if staff_name else 'Hospital Staff',
                                clinical_notes=final_notes
                            )
                    else:
                        if staff_name and staff_name.strip():
                            transfusion_table.objects.create(
                                BLOOD_REQUEST=req,
                                donor_id='ASSIGNED_DONOR',
                                blood_bag_id=f"BAG-{req.id:04d}",
                                quantity=req.units_required,
                                transfusion_date=datetime.date.today(),
                                staff_name=staff_name.strip(),
                                clinical_notes=final_notes
                            )
                            saved_count = 1

                # Mark request as COMPLETED (Fulfilled)
                req.request_status = 'COMPLETED'
                req.save()
                fulfillment_note = f"Transfusion details recorded for {saved_count} unit(s) and request REQ{req.id:04d} successfully marked as Fulfilled!"

                # Transfusion recipient patient must wait 90 days under ineligible status
                if req.PATIENT:
                    pat_donor = donor_table.objects.filter(
                        Q(LOGIN=req.PATIENT.LOGIN) | Q(USER=req.PATIENT.USER)
                    ).first()
                    if pat_donor:
                        pat_donor.eligibility_status = 'ineligible'
                        pat_donor.save(update_fields=['eligibility_status'])

                # Mark linked RESERVED allocations as USED
                blood_allocation_table.objects.filter(BLOOD_REQUEST=req, status='RESERVED').update(
                    status='USED',
                    notes='Blood confirmed used and transfused to patient.'
                )

                # Record donation for all respective donors, update status, and increment total donation
                updated_donors = record_donations_for_request(req, valid_rows)
                finalize_fulfilled_blood_request(req)
                donor_note = f" Respective donors received a message of donated and their total donations were incremented." if updated_donors else ""
                
                messages.success(request, f"{fulfillment_note}{donor_note}")
        except Exception as e:
            messages.error(request, f"Failed to record transfusion: {str(e)}")

    return redirect('/myapp/hospital_dashboard/')


def hospital_return_blood(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')
    
    if request.method == "POST":
        request_id = request.POST.get('request_id')
        transfusion_id = request.POST.get('transfusion_id')
        reason = request.POST.get('reason', 'Not required / unused by patient')
        try:
            req = blood_requests_table.objects.get(id=request_id)
            if transfusion_id:
                try:
                    tx = transfusion_table.objects.get(id=transfusion_id, BLOOD_REQUEST=req)
                    bag_id = tx.blood_bag_id
                    tx.delete()
                    
                    # Restore 1 unit to inventory
                    alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=req, status__in=['RESERVED', 'USED']).first()
                    if alloc:
                        inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=alloc.BLOOD_BANK, blood_group=alloc.blood_group).first()
                        if inv_item:
                            try:
                                avail = float(inv_item.units_available)
                            except (ValueError, TypeError):
                                avail = 0.0
                            inv_item.units_available = format_units(avail + 1)
                            inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                            inv_item.save()
                        if alloc.units_allocated > 1:
                            alloc.units_allocated -= 1
                            alloc.save()
                            dh = donation_history_table.objects.filter(
                                BLOOD_REQUEST=req,
                                BLOOD_BANK=alloc.BLOOD_BANK,
                                donation_type='Blood Bank Supply'
                            ).first()
                            if dh:
                                dh.units_donated = str(alloc.units_allocated)
                                dh.save(update_fields=['units_donated'])
                        else:
                            alloc.status = 'RETURNED'
                            alloc.notes = f"Returned unit by hospital ({req.HOSPITAL.hospital_name}). Reason: {reason}"
                            alloc.save()
                            donation_history_table.objects.filter(
                                BLOOD_REQUEST=req,
                                BLOOD_BANK=alloc.BLOOD_BANK,
                                donation_type='Blood Bank Supply'
                            ).delete()
                    
                    if not transfusion_table.objects.filter(BLOOD_REQUEST=req).exists():
                        req.request_status = 'APPROVED'
                        req.save()

                    messages.success(request, f"Unit {bag_id} successfully returned to blood bank inventory.")
                    return redirect('/myapp/hospital_dashboard/')
                except transfusion_table.DoesNotExist:
                    pass

            allocations = blood_allocation_table.objects.filter(BLOOD_REQUEST=req, status__in=['RESERVED', 'USED'])
            returned_units = 0
            for alloc in allocations:
                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=alloc.BLOOD_BANK, blood_group=alloc.blood_group).first()
                if inv_item:
                    try:
                        avail = float(inv_item.units_available)
                    except (ValueError, TypeError):
                        avail = 0.0
                    inv_item.units_available = format_units(avail + alloc.units_allocated)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()
                returned_units += alloc.units_allocated
                alloc.status = 'RETURNED'
                alloc.notes = f"Returned by hospital ({req.HOSPITAL.hospital_name}). Reason: {reason}"
                alloc.save()
                donation_history_table.objects.filter(
                    BLOOD_REQUEST=req,
                    BLOOD_BANK=alloc.BLOOD_BANK,
                    donation_type='Blood Bank Supply'
                ).delete()
            
            # Remove transfusion details for this request
            transfusion_table.objects.filter(BLOOD_REQUEST=req).delete()
            
            # Reset request status back to APPROVED so it can be handled if needed
            req.request_status = 'APPROVED'
            req.save()
            if returned_units > 0:
                messages.success(request, f"{returned_units} unit(s) of unused blood returned to blood bank inventory and transfusion details removed.")
            else:
                messages.success(request, "Transfusion details removed and request returned to blood bank.")
        except Exception as e:
            messages.error(request, f"Failed to return blood: {str(e)}")
            
    return redirect('/myapp/hospital_dashboard/')


def forgot_password(request):
    if request.method == "POST":
        username = request.POST.get('username')
        email = request.POST.get('email')
        
        try:
            user = User.objects.get(username=username, email=email)
            # Store verified user ID in session
            request.session['reset_user_id'] = user.id
            return redirect('reset_password')
        except User.DoesNotExist:
            messages.error(request, "Account details do not match or user does not exist!")
            return render(request, 'forgot_password.html')
            
    return render(request, 'forgot_password.html')


def reset_password(request):
    user_id = request.session.get('reset_user_id')
    if not user_id:
        return redirect('forgot_password')
        
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        return redirect('forgot_password')
        
    if request.method == "POST":
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')
        
        if password != confirm_password:
            messages.error(request, "Passwords do not match!")
            return render(request, 'reset_password.html')
            
        user.set_password(password)
        user.save()
        
        # Clear session key
        del request.session['reset_user_id']
        
        messages.success(request, "Password updated successfully! Please login.")
        return redirect('login')
        
    return render(request, 'reset_password.html')


def edit_profile(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        full_name = request.POST.get('full_name')
        email = request.POST.get('email')
        phone = request.POST.get('phone')
        blood_group = request.POST.get('blood_group')
        address = request.POST.get('address')
        username = request.POST.get('username')

        # Basic validations
        if phone and not re.match(r'^\d{10}$', phone):
            messages.error(request, "Phone number must be exactly 10 digits!")
            if request.user.groups.filter(name="patient").exists():
                return redirect('/myapp/patient_home/')
            elif request.user.groups.filter(name="hospital").exists():
                return redirect('/myapp/hospital_dashboard/')
            else:
                return redirect('/myapp/donor_home/')

        if email and not re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email):
            messages.error(request, "Please enter a valid email address!")
            if request.user.groups.filter(name="patient").exists():
                return redirect('/myapp/patient_home/')
            elif request.user.groups.filter(name="hospital").exists():
                return redirect('/myapp/hospital_dashboard/')
            else:
                return redirect('/myapp/donor_home/')

        # Check username uniqueness if modified
        if username:
            username = username.strip()
            if username and username.lower() != request.user.username.lower():
                if User.objects.filter(username__iexact=username).exclude(id=request.user.id).exists():
                    messages.error(request, "Username is already taken!")
                    if request.user.groups.filter(name="patient").exists():
                        return redirect('/myapp/patient_home/')
                    elif request.user.groups.filter(name="hospital").exists():
                        return redirect('/myapp/hospital_dashboard/')
                    else:
                        return redirect('/myapp/donor_home/')
                user = request.user
                user.username = username
                user.save()

        # Check email uniqueness if modified
        if email and email != request.user.email:
            if User.objects.filter(email__iexact=email).exclude(id=request.user.id).exists():
                messages.error(request, "Email is already taken!")
                if request.user.groups.filter(name="patient").exists():
                    return redirect('/myapp/patient_home/')
                elif request.user.groups.filter(name="hospital").exists():
                    return redirect('/myapp/hospital_dashboard/')
                else:
                    return redirect('/myapp/donor_home/')

        # Update User
        user = request.user
        if email:
            user.email = email
            user.save()

        # Update user_table Profile
        try:
            u_tab = user_table.objects.get(LOGIN=user)
            if full_name:
                u_tab.name = full_name
            if email:
                u_tab.email = email
            if phone:
                u_tab.phone = int(phone)
            u_tab.save()
        except user_table.DoesNotExist:
            pass

        # Update donor table entry (if exists) for blood_group, address, last_donation_date, eligibility_status
        try:
            donor = donor_table.objects.get(LOGIN=user)
            if blood_group:
                donor.blood_group = blood_group
            if address:
                donor.address = address
            
            # Check if total donation has been incremented using the process of donation in this application
            has_recorded_donations = donation_history_table.objects.filter(DONOR=donor).exists()
            if has_recorded_donations:
                # If donations have been recorded through the application, the donation date cannot be edited manually.
                # Lock last_donation_date to the latest completed donation date recorded in the system.
                latest_donation = donation_history_table.objects.filter(DONOR=donor).order_by('-donation_date', '-id').first()
                if latest_donation and latest_donation.donation_date:
                    donor.last_donation_date = latest_donation.donation_date
                    days_since = (datetime.date.today() - donor.last_donation_date).days
                    if days_since < 90:
                        donor.eligibility_status = 'ineligible'
                    else:
                        donor.eligibility_status = 'eligible'
            else:
                last_donation_str = request.POST.get('last_donation')
                if last_donation_str is not None:
                    if last_donation_str == '':
                        donor.last_donation_date = None
                        donor.eligibility_status = 'eligible'
                    else:
                        try:
                            last_donation_date = datetime.datetime.strptime(last_donation_str, "%Y-%m-%d").date()
                            if last_donation_date <= datetime.date.today():
                                donor.last_donation_date = last_donation_date
                                days_since = (datetime.date.today() - last_donation_date).days
                                if days_since < 90:
                                    donor.eligibility_status = 'ineligible'
                                else:
                                    donor.eligibility_status = 'eligible'
                        except ValueError:
                            pass

            is_med_eligible, _, _, _ = get_user_eligibility(donor.LOGIN, donor.USER)
            donor.eligibility_status = 'eligible' if is_med_eligible else 'ineligible'
            donor.save()
        except donor_table.DoesNotExist:
            pass

        # Update patient table entry (if exists) for name, blood_group, address
        try:
            patient = patient_table.objects.get(LOGIN=user)
            if full_name:
                patient.name = full_name
            if blood_group:
                patient.blood_group = blood_group
            if address:
                patient.address = address
            patient.save()
        except patient_table.DoesNotExist:
            pass

        # Update specific hospital table if applicable
        if user.groups.filter(name="hospital").exists():
            try:
                hosp = hospitl_table.objects.get(LOGIN=user)
                if full_name:
                    hosp.hospital_name = full_name
                contact_person = request.POST.get('contact_person')
                if contact_person:
                    hosp.contact_person = contact_person
                if phone:
                    hosp.phone = int(phone)
                if email:
                    hosp.email = email
                if address:
                    hosp.address = address
                hosp.save()
            except hospitl_table.DoesNotExist:
                pass
            messages.success(request, "Profile updated successfully!")
            return redirect('/myapp/hospital_dashboard/')

        messages.success(request, "Profile updated successfully!")
        if user.groups.filter(name="patient").exists() and not user.groups.filter(name="donor").exists():
            return redirect('/myapp/patient_home/')
        elif user.groups.filter(name="donor").exists() and not user.groups.filter(name="patient").exists():
            return redirect('/myapp/donor_home/')
        else:
            try:
                u_profile = user_table.objects.get(LOGIN=user)
                if u_profile.role == 'donor':
                    return redirect('/myapp/donor_home/')
            except Exception:
                pass
            return redirect('/myapp/patient_home/')

    if request.user.groups.filter(name="patient").exists():
        return redirect('/myapp/patient_home/')
    elif request.user.groups.filter(name="hospital").exists():
        return redirect('/myapp/hospital_dashboard/')
    else:
        return redirect('/myapp/donor_home/')


def accept_blood_request(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    check_and_update_timeouts()

    if request.method == "POST":
        request_id = request.POST.get('request_id')
        try:
            req = blood_requests_table.objects.get(id=request_id)
            
            # Check if user is a blood bank or hospital with blood bank
            bb = blood_banks_table.objects.filter(LOGIN=request.user).first()
            if not bb and request.user.groups.filter(name__in=['bloodbank', 'blood_bank']).exists():
                bb = blood_banks_table.objects.first()
            is_hospital_bb = False
            if not bb and request.user.groups.filter(name='hospital').exists():
                hosp = hospitl_table.objects.filter(LOGIN=request.user).first()
                if hosp and hosp.has_blood_bank == 'yes':
                    bb = ensure_hospital_blood_bank(hosp)
                    is_hospital_bb = True

            bb_redirect_url = '/myapp/hospital_dashboard/?tab=inventory' if is_hospital_bb else '/myapp/bloodbank_home/'

            if bb:
                units_req = parse_units_required(req.units_required)
                target_units = units_req

                inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bb, blood_group=req.blood_group).first()
                if not inv_item:
                    messages.error(request, f"No inventory record found for blood group {req.blood_group}.")
                    return redirect(bb_redirect_url)

                try:
                    avail = float(inv_item.units_available)
                except (ValueError, TypeError):
                    avail = 0.0

                if avail <= 0:
                    messages.error(request, f"Insufficient stock of {req.blood_group}! No units available in blood bank inventory to accept/supply.")
                    return redirect(bb_redirect_url)

                if avail >= target_units:
                    allocated_units = target_units
                    inv_item.units_available = format_units(avail - allocated_units)
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()

                    blood_allocation_table.objects.create(
                        BLOOD_REQUEST=req,
                        BLOOD_BANK=bb,
                        blood_group=req.blood_group,
                        units_allocated=int(round(allocated_units)) if allocated_units >= 1 else 1,
                        status='RESERVED',
                        notes=f"Accepted and supplied {allocated_units} unit(s) from blood bank inventory."
                    )

                    num_bags = max(1, int(math.ceil(allocated_units)))
                    for u in range(1, num_bags + 1):
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=f"BB-{bb.id:03d}",
                            blood_bag_id=f"BB-BAG-{req.id:04d}-{u:02d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=bb.contact_person if bb.contact_person else bb.blood_bank_name,
                            clinical_notes=f"Draft: Fulfilled by {bb.blood_bank_name} ({req.blood_group})"
                        )

                    req.request_status = 'DISPATCHED'
                    req.save()
                    messages.success(request, f"Blood request REQ{req.id:04d} accepted! {allocated_units} unit(s) decreased from blood bank inventory.")
                else:
                    allocated_units = avail
                    inv_item.units_available = '0'
                    inv_item.last_updated = timezone.localtime(timezone.now()).strftime('%Y-%m-%d %H:%M:%S')
                    inv_item.save()

                    blood_allocation_table.objects.create(
                        BLOOD_REQUEST=req,
                        BLOOD_BANK=bb,
                        blood_group=req.blood_group,
                        units_allocated=int(round(allocated_units)) if allocated_units >= 1 else 1,
                        status='RESERVED',
                        notes=f"Partially accepted and supplied {allocated_units} unit(s) from blood bank inventory."
                    )

                    num_bags = max(1, int(math.ceil(allocated_units)))
                    for u in range(1, num_bags + 1):
                        transfusion_table.objects.create(
                            BLOOD_REQUEST=req,
                            donor_id=f"BB-{bb.id:03d}",
                            blood_bag_id=f"BB-BAG-{req.id:04d}-{u:02d}",
                            quantity="1 Unit",
                            transfusion_date=datetime.date.today(),
                            staff_name=bb.contact_person if bb.contact_person else bb.blood_bank_name,
                            clinical_notes=f"Draft: Partially fulfilled by {bb.blood_bank_name} ({req.blood_group})"
                        )

                    req.request_status = 'DISPATCHED'
                    req.save()
                    messages.success(request, f"Blood request REQ{req.id:04d} accepted! Partially supplied {allocated_units} unit(s) decreased from blood bank inventory.")
                return redirect(bb_redirect_url)

            # 1. Eligibility check (Condition 1: Donated in last 90 days; Condition 2: Request completed on date X within last 90 days)
            is_eligible, ineligible_reason, next_elig_dt, days_rem = get_user_eligibility(request.user)
            if not is_eligible:
                messages.error(
                    request,
                    f"Failed to accept request. {ineligible_reason}"
                )
                if request.user.groups.filter(name="patient").exists():
                    return redirect('/myapp/patient_home/')
                else:
                    return redirect('/myapp/donor_home/')

            # 2. Check if this user has any active blood requests that are not completed/rejected/timed out
            patient_profile = patient_table.objects.filter(LOGIN=request.user).first()
            if patient_profile:
                has_active_request = blood_requests_table.objects.filter(
                    PATIENT=patient_profile
                ).exclude(request_status__in=['COMPLETED', 'REJECTED', 'TIMED OUT']).exists()
                
                if has_active_request:
                    messages.error(request, "Failed to accept request. You cannot accept other blood requests until your own active request is completed.")
                    if request.user.groups.filter(name="patient").exists():
                        return redirect('/myapp/patient_home/')
                    else:
                        return redirect('/myapp/donor_home/')

            # Check if donor profile exists for this user
            from myapp.models import donor_table
            donor = donor_table.objects.filter(LOGIN=request.user).first()
            
            # If no donor profile exists but they are a patient, auto-create a donor profile for them!
            if not donor and request.user.groups.filter(name="patient").exists():
                try:
                    patient_profile = patient_table.objects.get(LOGIN=request.user)
                    donor = donor_table.objects.create(
                        LOGIN=request.user,
                        USER=patient_profile.USER,
                        dob=patient_profile.dob if patient_profile.dob else datetime.date(2000, 1, 1),
                        blood_group=patient_profile.blood_group,
                        address=patient_profile.address,
                        eligibility_status='eligible' if is_eligible else 'ineligible'
                    )
                    # Add User to donor Group
                    from django.contrib.auth.models import Group
                    group, _ = Group.objects.get_or_create(name='donor')
                    request.user.groups.add(group)
                except patient_table.DoesNotExist:
                    pass
            
            if donor:
                expected_status = 'eligible' if is_eligible else 'ineligible'
                if donor.eligibility_status != expected_status:
                    donor.eligibility_status = expected_status
                    donor.save(update_fields=['eligibility_status'])

            if not donor:
                messages.error(request, "Failed to accept request. Please ensure you are registered as a donor.")
            elif (donor.USER and donor.USER.status == 'disabled') or not donor.LOGIN.is_active:
                messages.error(request, "Failed to accept request. Your donor account has been disabled by the administrator.")
            elif not is_eligible or donor.eligibility_status != 'eligible':
                messages.error(request, f"Failed to accept request. {ineligible_reason or 'You are currently not eligible to donate.'}")
            elif req.PATIENT.LOGIN == request.user:
                messages.error(request, "You cannot accept your own blood request!")
            else:
                today_str = datetime.date.today().strftime('%Y-%m-%d')
                response, created = donor_response_table.objects.get_or_create(
                    BLOOD_REQUEST=req,
                    DONOR=donor,
                    defaults={
                        'response_status': 'ACCEPTED',
                        'response_time': today_str
                    }
                )
                if not created:
                    response.response_status = 'ACCEPTED'
                    response.response_time = today_str
                    response.save()
                messages.success(request, "Request accepted! The hospital and patient have been notified.")
                if request.user.groups.filter(name="patient").exists():
                    return redirect('/myapp/patient_home/?tab=verified')
                else:
                    return redirect('/myapp/donor_home/?tab=verified')
        except Exception as e:
            messages.error(request, f"Failed to accept request: {str(e)}")

    if request.user.groups.filter(name__in=['bloodbank', 'blood_bank']).exists() or blood_banks_table.objects.filter(LOGIN=request.user).exists():
        return redirect('/myapp/bloodbank_home/')
    elif request.user.groups.filter(name="patient").exists():
        return redirect('/myapp/patient_home/')
    else:
        return redirect('/myapp/donor_home/')


def delete_blood_request(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    if request.method == "POST":
        request_id = request.POST.get('request_id')
        try:
            patient_profile = patient_table.objects.filter(LOGIN=request.user).first()
            if not patient_profile:
                messages.error(request, "Patient profile not found. You do not have permission to delete this request.")
            else:
                req = blood_requests_table.objects.get(id=request_id, PATIENT=patient_profile)
                if req.request_status == 'PENDING':
                    req_id_str = f"REQ-10{req.id}" if req.id < 100 else f"REQ-{req.id}"
                    cleanup_blood_request_donors_and_delete(req)
                    messages.success(request, f"Blood request ({req_id_str}) was successfully cancelled and deleted.")
                else:
                    messages.error(request, "Cannot delete request once it has been verified or processed by the medical facility.")
        except blood_requests_table.DoesNotExist:
            messages.error(request, "Blood request not found or you do not have permission to delete it.")
        except Exception as e:
            messages.error(request, f"Failed to delete request: {str(e)}")

    referer = request.META.get('HTTP_REFERER', '')
    if 'patient_home' in referer:
        return redirect('/myapp/patient_home/?tab=myrequests')
    elif 'donor_home' in referer:
        return redirect('/myapp/donor_home/?tab=myrequests')
    elif request.user.groups.filter(name="patient").exists() and not request.user.groups.filter(name="donor").exists():
        return redirect('/myapp/patient_home/?tab=myrequests')
    else:
        return redirect('/myapp/donor_home/?tab=myrequests')


def complete_blood_request(request):
    if not request.user.is_authenticated:
        return redirect('/myapp/loginpage/')

    # Only hospitals or administrators are authorized to mark requests as fulfilled/completed
    if not (request.user.groups.filter(name='hospital').exists() or request.user.is_superuser):
        messages.error(request, "Access denied. Only hospitals can mark a blood request as fulfilled.")
        referer = request.META.get('HTTP_REFERER', '')
        if 'patient_home' in referer:
            return redirect('/myapp/patient_home/?tab=myrequests')
        elif 'donor_home' in referer:
            return redirect('/myapp/donor_home/?tab=myrequests')
        elif request.user.groups.filter(name="patient").exists() and not request.user.groups.filter(name="donor").exists():
            return redirect('/myapp/patient_home/?tab=myrequests')
        else:
            return redirect('/myapp/donor_home/?tab=myrequests')

    if request.method == "POST":
        request_id = request.POST.get('request_id')
        try:
            req = blood_requests_table.objects.get(id=request_id)
            req.request_status = 'COMPLETED'
            req.save()

            # Mark any linked RESERVED allocations as USED
            from myapp.models import blood_allocation_table, transfusion_table
            blood_allocation_table.objects.filter(BLOOD_REQUEST=req, status='RESERVED').update(
                status='USED',
                notes='Blood confirmed used and transfused to patient.'
            )

            # Ensure a transfusion record exists
            if not transfusion_table.objects.filter(BLOOD_REQUEST=req).exists():
                transfusion_table.objects.create(
                    BLOOD_REQUEST=req,
                    donor_id='FULFILLED',
                    blood_bag_id=f"BAG-{req.id:04d}",
                    quantity=req.units_required,
                    transfusion_date=datetime.date.today(),
                    staff_name=request.user.username,
                    clinical_notes='Transfusion completed and request marked fulfilled by medical facility.'
                )

            record_donations_for_request(req)
            finalize_fulfilled_blood_request(req)

            # Transfusion recipient patient must wait 90 days under ineligible status
            if req.PATIENT:
                pat_donor = donor_table.objects.filter(
                    Q(LOGIN=req.PATIENT.LOGIN) | Q(USER=req.PATIENT.USER)
                ).first()
                if pat_donor:
                    pat_donor.eligibility_status = 'ineligible'
                    pat_donor.save(update_fields=['eligibility_status'])

            # Record donation for all respective donors, update status, and increment total donation
            updated_donors = record_donations_for_request(req)
            donor_note = f" Respective donors received a message of donated and their total donations were incremented." if updated_donors else ""

            req_id_str = f"REQ-10{req.id}" if req.id < 100 else f"REQ-{req.id}"
            messages.success(request, f"Blood request ({req_id_str}) was successfully marked as completed and fulfilled.{donor_note}")
        except blood_requests_table.DoesNotExist:
            messages.error(request, "Blood request not found or you do not have permission to update it.")
        except Exception as e:
            messages.error(request, f"Failed to complete request: {str(e)}")

    referer = request.META.get('HTTP_REFERER', '')
    if 'hospital_dashboard' in referer:
        return redirect('/myapp/hospital_dashboard/')
    elif request.user.groups.filter(name='hospital').exists():
        return redirect('/myapp/hospital_dashboard/')
    elif 'patient_home' in referer:
        return redirect('/myapp/patient_home/?tab=myrequests')
    elif 'donor_home' in referer:
        return redirect('/myapp/donor_home/?tab=myrequests')
    elif request.user.groups.filter(name="patient").exists() and not request.user.groups.filter(name="donor").exists():
        return redirect('/myapp/patient_home/?tab=myrequests')
    else:
        return redirect('/myapp/donor_home/?tab=myrequests')


