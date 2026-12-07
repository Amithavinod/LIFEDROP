import os
import sys
from pathlib import Path

# Add 'all files' directory to sys.path
all_files_path = Path(__file__).resolve().parent / "all files"
if str(all_files_path) not in sys.path:
    sys.path.insert(0, str(all_files_path))

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'blood_donation.settings')
import django
django.setup()

from django.conf import settings
from django.contrib.auth.models import User
from myapp.models import donor_table, user_table, donation_history_table, donor_response_table

print("Using database engine:", settings.DATABASES['default']['ENGINE'])
print("Using database name:", settings.DATABASES['default']['NAME'])

# Search for anamika1 or any anamika
donors = donor_table.objects.filter(LOGIN__username__icontains='anamika')
if not donors.exists():
    donors = donor_table.objects.filter(USER__name__icontains='anamika')

if not donors.exists():
    print("No donor found with username or name containing 'anamika'.")
    print("\nAll donors currently in database:")
    for d in donor_table.objects.all():
        u_name = d.USER.name if d.USER else 'None'
        print(f"ID: {d.id}, Username: {d.LOGIN.username}, Name: {u_name}, Last Donation Date: {d.last_donation_date}, Eligibility: {d.eligibility_status}")
    print("\nAll users:")
    for u in User.objects.all():
        print(f"ID: {u.id}, Username: {u.username}, Email: {u.email}")
else:
    for d in donors:
        u_name = d.USER.name if d.USER else 'None'
        print(f"\nFound Donor: ID={d.id}, Username={d.LOGIN.username}, Name={u_name}")
        print(f"  Current last_donation_date: {d.last_donation_date}")
        print(f"  Current eligibility_status: {d.eligibility_status}")

        # Check donation history
        history = list(donation_history_table.objects.filter(DONOR=d))
        print(f"  Donation history records count: {len(history)}")
        for h in history:
            print(f"    - ID={h.id}, Date={h.donation_date}, Group={h.blood_group}, Units={h.units_donated}, RequestID={h.BLOOD_REQUEST_id}")

        # Check responses
        responses = list(donor_response_table.objects.filter(DONOR=d))
        print(f"  Donor response records count: {len(responses)}")
        for r in responses:
            print(f"    - ID={r.id}, Status={r.response_status}, RequestID={r.BLOOD_REQUEST_id}")

        # Remove the last donation date
        d.last_donation_date = None
        d.eligibility_status = 'eligible'
        d.save()

        d.refresh_from_db()
        print(f"\nUPDATED Donor: ID={d.id}, Username={d.LOGIN.username}")
        print(f"  New last_donation_date: {d.last_donation_date}")
        print(f"  New eligibility_status: {d.eligibility_status}")
        print("Successfully removed last donation date and set eligibility to eligible!")
