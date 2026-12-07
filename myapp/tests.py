from django.test import TestCase, Client
from django.contrib.auth.models import User, Group
from myapp.models import hospitl_table, user_table, patient_table, blood_requests_table, donor_table, blood_banks_table, blood_inventory_table, donor_response_table, donation_history_table, appointment_table, blood_allocation_table, transfusion_table
import datetime
from django.core.files.uploadedfile import SimpleUploadedFile

# Monkeypatch Django's BaseContext.__copy__ to fix Python 3.14 compatibility bug
from django.template.context import BaseContext
def base_context_copy(self):
    duplicate = self.__class__.__new__(self.__class__)
    duplicate.__dict__.update(self.__dict__)
    duplicate.dicts = self.dicts[:]
    return duplicate
BaseContext.__copy__ = base_context_copy

class DonorRegistrationValidationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.url = '/myapp/donor_registration/'

    def test_valid_registration(self):
        response = self.client.post(self.url, {
            'full_name': 'Test Donor',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'valid_donor@test.com',
            'address': '123 Test St',
            'last_donation': '2026-04-01',
            'username': 'testdonor1',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertRedirects(response, '/myapp/loginpage/')
        self.assertTrue(User.objects.filter(username='testdonor1').exists())

    def test_underage_registration_fails(self):
        dob_under_18 = (datetime.date.today() - datetime.timedelta(days=365 * 10)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'full_name': 'Young Donor',
            'dob': dob_under_18,
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'young@test.com',
            'address': '123 Test St',
            'last_donation': '',
            'username': 'youngdonor',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You must be at least 18 years old")
        self.assertFalse(User.objects.filter(username='youngdonor').exists())

    def test_over_150_age_donor_registration_fails(self):
        dob_over_150 = (datetime.date.today() - datetime.timedelta(days=365 * 152)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'full_name': 'Ancient Donor',
            'dob': dob_over_150,
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'ancient@test.com',
            'address': '123 Test St',
            'last_donation': '',
            'username': 'ancientdonor',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Age must be at most 150 years old")
        self.assertFalse(User.objects.filter(username='ancientdonor').exists())

    def test_invalid_phone_fails(self):
        response = self.client.post(self.url, {
            'full_name': 'Phone Test',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '987654321', # 9 digits
            'email': 'phone@test.com',
            'address': '123 Test St',
            'last_donation': '',
            'username': 'phonetest',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Phone number must be exactly 10 digits")
        self.assertFalse(User.objects.filter(username='phonetest').exists())

    def test_invalid_email_fails(self):
        response = self.client.post(self.url, {
            'full_name': 'Email Test',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'invalidemail', # invalid format
            'address': '123 Test St',
            'last_donation': '',
            'username': 'emailtest',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a valid email address")
        self.assertFalse(User.objects.filter(username='emailtest').exists())

    def test_recent_last_donation_success_ineligible(self):
        recent_date = (datetime.date.today() - datetime.timedelta(days=30)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'full_name': 'Recent Donor',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'recent@test.com',
            'address': '123 Test St',
            'last_donation': recent_date,
            'username': 'recentdonor',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 302)
        donor = donor_table.objects.get(USER__LOGIN__username='recentdonor')
        self.assertEqual(donor.eligibility_status, 'ineligible')

    def test_future_last_donation_fails(self):
        future_date = (datetime.date.today() + datetime.timedelta(days=5)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'full_name': 'Future Donor',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'future@test.com',
            'address': '123 Test St',
            'last_donation': future_date,
            'username': 'futuredonor',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Last donation date cannot be in the future")
        self.assertFalse(User.objects.filter(username='futuredonor').exists())


class PatientRegistrationValidationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.url = '/myapp/patient_registration/'
        
        # Create a test hospital for Patient registration
        h_user = User.objects.create_user(username='testhosp', password='Password@123', email='testhosp@gmail.com')
        group, _ = Group.objects.get_or_create(name='hospital')
        h_user.groups.add(group)
        
        h_user_tab = user_table.objects.create(
            LOGIN=h_user,
            name='Test Hospital',
            email='testhosp@gmail.com',
            phone=9876543210,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        
        self.hospital = hospitl_table.objects.create(
            LOGIN=h_user,
            USER=h_user_tab,
            hospital_name='Test Hospital',
            license_number='LIC123',
            address='123 Hospital Rd',
            contact_person='Dr. Test',
            phone=9876543210,
            email='testhosp@gmail.com',
            status='active'
        )

    def test_valid_patient_registration(self):
        response = self.client.post(self.url, {
            'full_name': 'Test Patient',
            'dob': '2000-01-01',
            'gender': 'Male',
            'blood_group': 'O+',
            'phone': '9876543210',
            'email': 'patient@test.com',
            'address': '123 Test Rd',
            'hospital': self.hospital.id,
            'username': 'testpatient',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertRedirects(response, '/myapp/loginpage/')
        self.assertTrue(User.objects.filter(username='testpatient').exists())
        # Check patient dob is stored
        patient = patient_table.objects.get(LOGIN__username='testpatient')
        self.assertEqual(patient.dob, datetime.date(2000, 1, 1))

    def test_underage_patient_registration_fails(self):
        dob_under_18 = (datetime.date.today() - datetime.timedelta(days=365 * 10)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'full_name': 'Young Patient',
            'dob': dob_under_18,
            'gender': 'Male',
            'blood_group': 'O+',
            'phone': '9876543210',
            'email': 'youngpatient@test.com',
            'address': '123 Test Rd',
            'hospital': self.hospital.id,
            'username': 'youngpatient',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You must be at least 18 years old")
        self.assertFalse(User.objects.filter(username='youngpatient').exists())

    def test_over_150_age_patient_registration_fails(self):
        dob_over_150 = (datetime.date.today() - datetime.timedelta(days=365 * 152)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'full_name': 'Ancient Patient',
            'dob': dob_over_150,
            'gender': 'Male',
            'blood_group': 'O+',
            'phone': '9876543210',
            'email': 'ancientpatient@test.com',
            'address': '123 Test Rd',
            'hospital': self.hospital.id,
            'username': 'ancientpatient',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Age must be at most 150 years old")
        self.assertFalse(User.objects.filter(username='ancientpatient').exists())

    def test_invalid_phone_fails(self):
        response = self.client.post(self.url, {
            'full_name': 'Patient Phone Test',
            'dob': '2000-01-01',
            'gender': 'Male',
            'blood_group': 'O+',
            'phone': '987654321', # 9 digits
            'email': 'patientphone@test.com',
            'address': '123 Test Rd',
            'hospital': self.hospital.id,
            'username': 'patientphone',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Phone number must be exactly 10 digits")

    def test_invalid_email_fails(self):
        response = self.client.post(self.url, {
            'full_name': 'Patient Email Test',
            'dob': '2000-01-01',
            'gender': 'Male',
            'blood_group': 'O+',
            'phone': '9876543210',
            'email': 'invalidemail',
            'address': '123 Test Rd',
            'hospital': self.hospital.id,
            'username': 'patientemail',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a valid email address")


class HospitalRegistrationValidationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.url = '/myapp/hospital_registration/'

    def test_valid_hospital_registration(self):
        response = self.client.post(self.url, {
            'hospital_name': 'City General Hospital',
            'license_number': 'LIC7890',
            'address': '789 City Rd',
            'contact_person': 'Dr. Alice',
            'phone': '9876543210',
            'email': 'cityhosp@test.com',
            'username': 'cityhosp',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertRedirects(response, '/myapp/loginpage/')
        self.assertTrue(User.objects.filter(username='cityhosp').exists())

    def test_invalid_phone_fails(self):
        response = self.client.post(self.url, {
            'hospital_name': 'City General Hospital',
            'license_number': 'LIC7890',
            'address': '789 City Rd',
            'contact_person': 'Dr. Alice',
            'phone': '98765432', # 8 digits
            'email': 'cityhosp@test.com',
            'username': 'cityhosp',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Phone number must be exactly 10 digits")

    def test_invalid_email_fails(self):
        response = self.client.post(self.url, {
            'hospital_name': 'City General Hospital',
            'license_number': 'LIC7890',
            'address': '789 City Rd',
            'contact_person': 'Dr. Alice',
            'phone': '9876543210',
            'email': 'invalidemail',
            'username': 'cityhosp',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a valid email address")


class BloodBankRegistrationValidationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.url = '/myapp/bloodbank_registration/'

    def test_valid_bloodbank_registration(self):
        response = self.client.post(self.url, {
            'bloodbank_name': 'Central Blood Bank',
            'license_number': 'LIC999',
            'contact_person': 'John Bank',
            'address': '999 Bank Rd',
            'phone': '9876543210',
            'email': 'centralbank@test.com',
            'username': 'centralbank',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertRedirects(response, '/myapp/loginpage/')
        self.assertTrue(User.objects.filter(username='centralbank').exists())

    def test_invalid_phone_fails(self):
        response = self.client.post(self.url, {
            'bloodbank_name': 'Central Blood Bank',
            'license_number': 'LIC999',
            'contact_person': 'John Bank',
            'address': '999 Bank Rd',
            'phone': '98765432101', # 11 digits
            'email': 'centralbank@test.com',
            'username': 'centralbank',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Phone number must be exactly 10 digits")

    def test_invalid_email_fails(self):
        response = self.client.post(self.url, {
            'bloodbank_name': 'Central Blood Bank',
            'license_number': 'LIC999',
            'contact_person': 'John Bank',
            'address': '999 Bank Rd',
            'phone': '9876543210',
            'email': 'invalidemail',
            'username': 'centralbank',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a valid email address")


class PatientBloodRequestValidationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.url = '/myapp/patient_blood_request/'
        
        # Create a test hospital
        h_user = User.objects.create_user(username='testhosp2', password='Password@123', email='testhosp2@gmail.com')
        group_h, _ = Group.objects.get_or_create(name='hospital')
        h_user.groups.add(group_h)
        h_user_tab = user_table.objects.create(
            LOGIN=h_user,
            name='Test Hospital 2',
            email='testhosp2@gmail.com',
            phone=9876543210,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=h_user,
            USER=h_user_tab,
            hospital_name='Test Hospital 2',
            license_number='LIC777',
            address='777 Hosp St',
            contact_person='Dr. Bob',
            phone=9876543210,
            email='testhosp2@gmail.com',
            status='active'
        )

        # Create a test patient and force login
        self.p_user = User.objects.create_user(username='testpatient2', password='Password@123', email='p2@gmail.com')
        group_p, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(group_p)
        self.p_user_tab = user_table.objects.create(
            LOGIN=self.p_user,
            name='Test Patient 2',
            email='p2@gmail.com',
            phone=9876543210,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user,
            USER=self.p_user_tab,
            HOSPITAL=self.hospital,
            name='Test Patient 2',
            blood_group='O+',
            address='Test Address'
        )
        self.client.force_login(self.p_user)

    def test_valid_blood_request(self):
        # Optional document can be added, let's test upload too
        document = SimpleUploadedFile("prescription.png", b"file_content", content_type="image/png")
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'Relative Patient',
            'age': '45',
            'blood_group': 'O+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': tomorrow,
            'description': 'Emergency surgery requirement.',
            'document': document
        })
        self.assertRedirects(response, '/myapp/patient_home/')
        self.assertTrue(blood_requests_table.objects.filter(patient_name='Relative Patient').exists())

    def test_past_date_fails(self):
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'Relative Patient',
            'age': '45',
            'blood_group': 'O+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': yesterday,
            'description': 'Emergency surgery requirement.'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Required date cannot be in the past")
        self.assertFalse(blood_requests_table.objects.filter(patient_name='Relative Patient').exists())

    def test_invalid_age_fails(self):
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'Relative Patient',
            'age': '-5', # negative
            'blood_group': 'O+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': tomorrow,
            'description': 'Emergency surgery requirement.'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a valid age")

    def test_age_over_150_fails(self):
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'Relative Patient',
            'age': '151',
            'blood_group': 'O+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': tomorrow,
            'description': 'Emergency surgery requirement.'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a valid age")
        self.assertFalse(blood_requests_table.objects.filter(patient_name='Relative Patient', age=151).exists())

    def test_valid_age_150_succeeds(self):
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'Centenarian Patient',
            'age': '150',
            'blood_group': 'O+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': tomorrow,
            'description': 'Blood request for elder patient.'
        })
        self.assertRedirects(response, '/myapp/patient_home/')
        self.assertTrue(blood_requests_table.objects.filter(patient_name='Centenarian Patient', age=150).exists())

    def test_invalid_file_type_fails(self):
        document = SimpleUploadedFile("prescription.txt", b"file_content", content_type="text/plain")
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'Relative Patient',
            'age': '45',
            'blood_group': 'O+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': tomorrow,
            'description': 'Emergency surgery requirement.',
            'document': document
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Supported file formats are JPG, PNG, or PDF")

    def test_get_request_passes_profile_and_age(self):
        # Set patient DOB to exactly 30 years ago
        today = datetime.date.today()
        try:
            self.patient.dob = today.replace(year=today.year - 30)
        except ValueError:
            self.patient.dob = today.replace(year=today.year - 30, day=28)
        self.patient.save()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('patient_profile', response.context)
        self.assertEqual(response.context['patient_age'], 30)

    def test_request_blood_for_minor_succeeds(self):
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post(self.url, {
            'patient_name': 'My Little Child',
            'age': '6', # age under 18
            'blood_group': 'O+',
            'units_required': '1 Unit',
            'hospital': self.hospital.id,
            'location': 'Kozhikode',
            'required_date': tomorrow,
            'description': 'Child needs blood for minor surgery.'
        })
        self.assertRedirects(response, '/myapp/patient_home/')
        self.assertTrue(blood_requests_table.objects.filter(patient_name='My Little Child', age=6).exists())


class PatientLoginRedirectionAndProfileEditTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Set up group and hospital
        self.hospital_group, _ = Group.objects.get_or_create(name='hospital')
        self.patient_group, _ = Group.objects.get_or_create(name='patient')
        
        self.h_user = User.objects.create_user(username='testhosp3', password='Password@123', email='testhosp3@gmail.com')
        self.h_user.groups.add(self.hospital_group)
        self.h_user_tab = user_table.objects.create(
            LOGIN=self.h_user,
            name='Test Hospital 3',
            email='testhosp3@gmail.com',
            phone=9876543210,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user,
            USER=self.h_user_tab,
            hospital_name='Test Hospital 3',
            license_number='LIC888',
            address='888 Hosp Rd',
            contact_person='Dr. Charlie',
            phone=9876543210,
            email='testhosp3@gmail.com',
            status='active'
        )

        # Create patient
        self.p_user = User.objects.create_user(username='testpatient3', password='Password@123', email='p3@gmail.com')
        self.p_user.groups.add(self.patient_group)
        self.p_user_tab = user_table.objects.create(
            LOGIN=self.p_user,
            name='Original Name',
            email='p3@gmail.com',
            phone=9876543210,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user,
            USER=self.p_user_tab,
            HOSPITAL=self.hospital,
            name='Original Name',
            blood_group='O+',
            address='Original Address',
            is_first_login=True
        )

    def test_first_and_second_login_redirection(self):
        # First login redirect
        response = self.client.post('/myapp/login_get/', {
            'username': 'testpatient3',
            'password': 'Password@123'
        })
        self.assertRedirects(response, '/myapp/patient_blood_request/')
        
        # Check database is_first_login is now False
        self.patient.refresh_from_db()
        self.assertFalse(self.patient.is_first_login)

        # Logout and login again (second login)
        self.client.logout()
        response2 = self.client.post('/myapp/login_get/', {
            'username': 'testpatient3',
            'password': 'Password@123'
        })
        self.assertRedirects(response2, '/myapp/patient_home/')

    def test_edit_profile(self):
        self.client.force_login(self.p_user)
        # Edit profile POST request
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'Updated Name',
            'email': 'updated@gmail.com',
            'phone': '8888888888',
            'blood_group': 'B+',
            'address': 'Updated Address'
        })
        self.assertRedirects(response, '/myapp/patient_home/')

        # Verify DB updates
        self.p_user.refresh_from_db()
        self.p_user_tab.refresh_from_db()
        self.patient.refresh_from_db()

        self.assertEqual(self.p_user.email, 'updated@gmail.com')
        self.assertEqual(self.p_user_tab.name, 'Updated Name')
        self.assertEqual(self.p_user_tab.phone, 8888888888)
        self.assertEqual(self.patient.name, 'Updated Name')
        self.assertEqual(self.patient.blood_group, 'B+')
        self.assertEqual(self.patient.address, 'Updated Address')

    def test_accept_blood_request(self):
        from myapp.models import blood_requests_table, donor_table, donor_response_table
        
        # Create a donor user & profile
        d_user = User.objects.create_user(username='testdonor3', password='Password@123', email='d3@gmail.com')
        group_d, _ = Group.objects.get_or_create(name='donor')
        d_user.groups.add(group_d)
        d_user_tab = user_table.objects.create(
            LOGIN=d_user,
            name='Test Donor 3',
            email='d3@gmail.com',
            phone=9876543210,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )
        donor = donor_table.objects.create(
            LOGIN=d_user,
            USER=d_user_tab,
            dob='2000-01-01',
            blood_group='O+',
            address='Donor address',
            eligibility_status='eligible'
        )
        
        # Create a blood request
        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='2 Units',
            location='Kozhikode',
            description='Need blood',
            request_status='APPROVED',
            emergency='yes',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            verified_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        
        # Log in as donor and accept request
        self.client.force_login(d_user)
        response = self.client.post('/myapp/accept_blood_request/', {
            'request_id': req.id
        })
        self.assertRedirects(response, '/myapp/donor_home/?tab=verified')
        
        # Verify response recorded in DB
        self.assertTrue(donor_response_table.objects.filter(BLOOD_REQUEST=req, DONOR=donor).exists())

        # Verify request is hidden from verified_requests and NOT placed in my_requests
        donor_home_res = self.client.get('/myapp/donor_home/')
        self.assertNotIn(req, donor_home_res.context['verified_requests'])
        self.assertNotIn(req, donor_home_res.context['my_requests'])

    def test_patient_becomes_donor_after_first_request(self):
        from myapp.models import donor_table
        
        # Verify user is not a donor initially
        self.assertFalse(donor_table.objects.filter(LOGIN=self.p_user).exists())
        self.assertFalse(self.p_user.groups.filter(name='donor').exists())

        # Submit a blood request
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        self.client.force_login(self.p_user)
        response = self.client.post('/myapp/patient_blood_request/', {
            'patient_name': 'My Relative',
            'age': '30',
            'blood_group': 'O+',
            'units_required': '1 Unit',
            'hospital': self.hospital.id,
            'location': 'City',
            'required_date': tomorrow,
            'description': 'Need blood urgently'
        })
        self.assertRedirects(response, '/myapp/patient_home/')
        
        # Verify patient has now become a donor
        self.assertTrue(donor_table.objects.filter(LOGIN=self.p_user).exists())
        self.assertTrue(self.p_user.groups.filter(name='donor').exists())

        donor = donor_table.objects.get(LOGIN=self.p_user)
        self.assertEqual(donor.blood_group, 'O+')
        self.assertEqual(donor.eligibility_status, 'eligible')

    def test_patient_can_accept_blood_request(self):
        from myapp.models import blood_requests_table, donor_table, donor_response_table
        
        # Create another patient's blood request
        other_p_user = User.objects.create_user(username='otherpatient', password='Password@123', email='other@gmail.com')
        other_p_user_tab = user_table.objects.create(
            LOGIN=other_p_user,
            name='Other Patient',
            email='other@gmail.com',
            phone=9876543210,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        other_patient = patient_table.objects.create(
            LOGIN=other_p_user,
            USER=other_p_user_tab,
            HOSPITAL=self.hospital,
            name='Other Patient',
            blood_group='O+',
            address='Other Address'
        )
        
        req = blood_requests_table.objects.create(
            PATIENT=other_patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='2 Units',
            location='Kozhikode',
            description='Need blood',
            request_status='APPROVED',
            emergency='yes',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            verified_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        
        # Patient 3 is logged in. They have not made any requests, so they are not a donor yet.
        self.client.force_login(self.p_user)
        self.assertFalse(donor_table.objects.filter(LOGIN=self.p_user).exists())

        # Accept other patient's request
        response = self.client.post('/myapp/accept_blood_request/', {
            'request_id': req.id
        })
        self.assertRedirects(response, '/myapp/patient_home/?tab=verified')
        
        # Verify donor profile was automatically created and response is recorded
        self.assertTrue(donor_table.objects.filter(LOGIN=self.p_user).exists())
        donor = donor_table.objects.get(LOGIN=self.p_user)
        self.assertTrue(donor_response_table.objects.filter(BLOOD_REQUEST=req, DONOR=donor).exists())

        # Verify request is hidden from verified_requests and NOT placed in my_requests in patient_home
        pat_home_res = self.client.get('/myapp/patient_home/')
        self.assertNotIn(req, pat_home_res.context['verified_requests'])
        self.assertNotIn(req, pat_home_res.context['my_requests'])

    def test_patient_cannot_accept_own_blood_request(self):
        from myapp.models import blood_requests_table, donor_table, donor_response_table
        
        # Patient 3 creates a request, automatically becomes a donor
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        self.client.force_login(self.p_user)
        self.client.post('/myapp/patient_blood_request/', {
            'patient_name': 'Self',
            'age': '30',
            'blood_group': 'O+',
            'units_required': '1 Unit',
            'hospital': self.hospital.id,
            'location': 'City',
            'required_date': tomorrow,
            'description': 'Need blood'
        })
        
        req = blood_requests_table.objects.filter(PATIENT=self.patient).first()
        req.request_status = 'APPROVED'
        req.save()
        
        # Try to accept own request
        response = self.client.post('/myapp/accept_blood_request/', {
            'request_id': req.id
        })
        
        # Verify request redirect and that it was NOT accepted
        self.assertRedirects(response, '/myapp/patient_home/')
        donor = donor_table.objects.get(LOGIN=self.p_user)
        self.assertFalse(donor_response_table.objects.filter(BLOOD_REQUEST=req, DONOR=donor).exists())


class HospitalDashboardAndActionsTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User, Group
        from myapp.models import hospitl_table, patient_table, user_table, blood_requests_table

        # Setup hospital user
        self.h_user = User.objects.create_user(username='testhospital', password='Password@123', email='h@gmail.com')
        group_h, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(group_h)
        self.h_user_tab = user_table.objects.create(
            LOGIN=self.h_user,
            name='Test Hospital',
            email='h@gmail.com',
            phone=9999999999,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user,
            USER=self.h_user_tab,
            hospital_name='Test Hospital',
            license_number='LIC123456',
            address='Hospital Road',
            contact_person='Dr. Smith',
            phone=9999999999,
            email='h@gmail.com',
            status='active'
        )

        # Setup patient user
        self.p_user = User.objects.create_user(username='testpatient', password='Password@123', email='p@gmail.com')
        group_p, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(group_p)
        self.p_user_tab = user_table.objects.create(
            LOGIN=self.p_user,
            name='Test Patient',
            email='p@gmail.com',
            phone=8888888888,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user,
            USER=self.p_user_tab,
            name='Test Patient',
            dob='2000-01-01',
            blood_group='O+',
            address='Patient address',
            is_first_login=False
        )

        # Pending Request
        self.req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='2 Units',
            location='Ward A',
            description='Needs blood urgently',
            request_status='PENDING',
            emergency='no',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            verified_at=''
        )

    def test_hospital_dashboard_view(self):
        self.client.force_login(self.h_user)
        response = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('pending_requests', response.context)
        self.assertIn('all_requests', response.context)
        self.assertIn('transfusion_records', response.context)
        self.assertIn('new_requests_today', response.context)
        self.assertIn('approved_requests_today', response.context)
        self.assertIn('fulfilled_today', response.context)
        self.assertIn('donors_accepted', response.context)
        self.assertIn('completed_count', response.context)
        self.assertContains(response, "Today's Activity")
        self.assertContains(response, "New Requests")
        self.assertContains(response, "Approved Requests")
        self.assertContains(response, "Requests Fulfilled")
        self.assertContains(response, "Total Donors Accepted")
        self.assertContains(response, "All Requests")
        # Ensure question mark icon and topbar notification icon are removed from top navbar
        self.assertNotContains(response, 'class="btn-header-action"><i class="bi bi-question-circle"></i>')
        self.assertNotContains(response, 'class="btn-header-action" onclick="switchTab(\'notifications\')">')

    def test_hospital_approve_request(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_approve_request/', {
            'request_id': self.req.id,
            'remarks': 'Approved by Dr. Smith'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'APPROVED')
        self.assertIn('Approved by Dr. Smith', self.req.description)

    def test_hospital_reject_request(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_reject_request/', {
            'request_id': self.req.id,
            'remarks': 'Incorrect detail'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'REJECTED')
        self.assertIn('Incorrect detail', self.req.description)

    def test_hospital_create_emergency_request(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_create_emergency/', {
            'patient_name': 'Emergency Patient',
            'age': '35',
            'gender': 'Male',
            'blood_group': 'B+',
            'units_required': '3 Units',
            'hospital': self.hospital.id,
            'location': 'ICU',
            'description': 'Accident emergency'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        from myapp.models import blood_requests_table
        new_req = blood_requests_table.objects.filter(patient_name='Emergency Patient').first()
        self.assertIsNotNone(new_req)
        self.assertEqual(new_req.request_status, 'APPROVED')
        self.assertEqual(new_req.emergency, 'yes')
        self.assertEqual(new_req.age, 35)
        self.assertFalse(bool(new_req.document))

        # Verify emergencyModal does not ask for document upload
        dash_res = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(dash_res.status_code, 200)
        self.assertNotContains(dash_res, '<input type="file" name="document"')

    def test_hospital_create_emergency_invalid_age_fails(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_create_emergency/', {
            'patient_name': 'Emergency Patient Over Age',
            'age': '151',
            'gender': 'Male',
            'blood_group': 'B+',
            'units_required': '3 Units',
            'hospital': self.hospital.id,
            'location': 'ICU',
            'description': 'Accident emergency'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        from myapp.models import blood_requests_table
        self.assertFalse(blood_requests_table.objects.filter(patient_name='Emergency Patient Over Age').exists())

    def test_hospital_save_transfusion(self):
        # Set request as APPROVED first
        self.req.request_status = 'APPROVED'
        self.req.save()

        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.req.id,
            'donor_id': 'DONOR100',
            'blood_bag_id': 'BAG100',
            'quantity': '300 ml',
            'staff_name': 'Nurse Stella',
            'clinical_notes': 'Successful transfusion'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        
        # Verify status set to COMPLETED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'COMPLETED')
        
        # Verify transfusion log
        from myapp.models import transfusion_table
        tx = transfusion_table.objects.filter(BLOOD_REQUEST=self.req).first()
        self.assertIsNotNone(tx)
        self.assertEqual(tx.donor_id, 'DONOR100')
        self.assertEqual(tx.staff_name, 'Nurse Stella')

    def test_hospital_edit_profile(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'Updated Hospital Name',
            'contact_person': 'Dr. John',
            'phone': '7777777777',
            'email': 'updated@hospital.com',
            'address': 'New Hospital Address'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.hospital_name, 'Updated Hospital Name')
        self.assertEqual(self.hospital.contact_person, 'Dr. John')
        self.assertEqual(self.hospital.phone, 7777777777)
        self.assertEqual(self.hospital.email, 'updated@hospital.com')
        self.assertEqual(self.hospital.address, 'New Hospital Address')


class BloodBankDashboardAndActionsTests(TestCase):
    def setUp(self):
        from myapp.models import blood_banks_table, donor_table
        # Setup bloodbank user
        self.bb_user = User.objects.create_user(username='testbloodbank', password='Password@123', email='bb@gmail.com')
        group_bb, _ = Group.objects.get_or_create(name='bloodbank')
        self.bb_user.groups.add(group_bb)
        self.bb_user_tab = user_table.objects.create(
            LOGIN=self.bb_user,
            name='Test Blood Bank',
            email='bb@gmail.com',
            phone=9999999999,
            role='bloodbank',
            status='active',
            created_at=datetime.date.today()
        )
        self.bloodbank = blood_banks_table.objects.create(
            LOGIN=self.bb_user,
            blood_bank_name='Test Blood Bank',
            license_number='LIC-BB-123',
            address='Blood Street',
            contact_person='Dr. Hema',
            phone=9999999999,
            email='bb@gmail.com',
            status='active'
        )

        # Setup patient and request to test fulfillment
        self.h_user = User.objects.create_user(username='bb_hosp', password='Password@123', email='bbh@gmail.com')
        group_h, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(group_h)
        self.h_user_tab = user_table.objects.create(
            LOGIN=self.h_user,
            name='BB Hospital',
            email='bbh@gmail.com',
            phone=9999999999,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user,
            USER=self.h_user_tab,
            hospital_name='BB Hospital',
            license_number='LIC-H-123',
            address='Hospital Street',
            contact_person='Dr. Alice',
            phone=9999999999,
            email='bbh@gmail.com',
            status='active'
        )

        self.p_user = User.objects.create_user(username='bb_patient', password='Password@123', email='bbp@gmail.com')
        group_p, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(group_p)
        self.p_user_tab = user_table.objects.create(
            LOGIN=self.p_user,
            name='BB Patient',
            email='bbp@gmail.com',
            phone=8888888888,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user,
            USER=self.p_user_tab,
            name='BB Patient',
            dob='2000-01-01',
            blood_group='O+',
            address='Patient address',
            is_first_login=False
        )

        self.req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='2 Units',
            location='Ward B',
            description='Needs blood urgently',
            request_status='APPROVED',
            emergency='no',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            verified_at=datetime.date.today().strftime('%Y-%m-%d')
        )

        # Setup inventory
        from myapp.models import blood_inventory_table
        blood_groups = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-']
        for bg in blood_groups:
            blood_inventory_table.objects.create(
                BLOOD_BANK=self.bloodbank,
                blood_group=bg,
                units_available='0',
                last_updated=datetime.date.today().strftime('%Y-%m-%d')
            )

    def test_bloodbank_dashboard_view(self):
        self.client.force_login(self.bb_user)
        response = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('inventory', response.context)
        self.assertIn('total_units', response.context)
        self.assertIn('low_stock_alerts', response.context)
        self.assertNotContains(response, 'Sorted by Proximity')
        self.assertNotContains(response, 'Real-Time Feed')
        self.assertNotContains(response, 'bi-question-circle')
        
        # Verify A+ inventory is initialized to 0
        from myapp.models import blood_inventory_table
        item = blood_inventory_table.objects.filter(BLOOD_BANK=self.bloodbank, blood_group='A+').first()
        self.assertIsNotNone(item)
        self.assertEqual(item.units_available, '0')

    def test_all_requests_in_system_ordered_by_created_at(self):
        r1 = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='B+', units_required='1 Unit',
            location='Location 1', description='Desc 1', request_status='APPROVED', emergency='no',
            created_at='2026-05-10'
        )
        r2 = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='A+', units_required='2 Units',
            location='Location 2', description='Desc 2', request_status='PENDING', emergency='no',
            created_at='2026-10-20'
        )
        r3 = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='O+', units_required='3 Units',
            location='Location 3', description='Desc 3', request_status='APPROVED', emergency='no',
            created_at='2026-08-15'
        )
        self.client.force_login(self.bb_user)
        response = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(response.status_code, 200)
        reqs = response.context['all_requests']
        req_ids = [r.id for r in reqs if r.id in [r1.id, r2.id, r3.id]]
        self.assertEqual(req_ids, [r2.id, r3.id, r1.id])

    def test_update_inventory(self):
        self.client.force_login(self.bb_user)
        response = self.client.post('/myapp/bloodbank_home/', {
            'action': 'update_inventory',
            'units_A+': '15',
            'units_O+': '8'
        })
        self.assertRedirects(response, '/myapp/bloodbank_home/')
        
        from myapp.models import blood_inventory_table
        item_ap = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='A+')
        self.assertEqual(item_ap.units_available, '15')
        item_op = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        self.assertEqual(item_op.units_available, '8')

    def test_fulfill_request_success_and_deduction(self):
        from myapp.models import blood_inventory_table, blood_allocation_table
        
        # Set O+ stock to 10 units first
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '10'
        inv_item.save()

        self.client.force_login(self.bb_user)
        response = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(response, '/myapp/bloodbank_home/')
        
        # Verify status is DISPATCHED (temporarily allocated/reserved)
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'DISPATCHED')
        
        # Verify units_required remains unchanged (2 Units)
        self.assertEqual(self.req.units_required, '2 Units')
        
        # Verify inventory was temporarily deducted (10 - 2 = 8 units)
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '8')

        # Verify allocation record created with status RESERVED
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bloodbank).first()
        self.assertIsNotNone(alloc)
        self.assertEqual(alloc.status, 'RESERVED')
        self.assertEqual(alloc.units_allocated, 2)

        # Verify transfusion records created for the fulfilled units
        from myapp.models import transfusion_table
        txs = transfusion_table.objects.filter(BLOOD_REQUEST=self.req)
        self.assertEqual(txs.count(), 2)
        for tx in txs:
            self.assertEqual(tx.donor_id, f"BB-{self.bloodbank.id:03d}")
            self.assertEqual(tx.quantity, '1 Unit')
            self.assertTrue(tx.blood_bag_id.startswith(f"BB-BAG-{self.req.id:04d}"))

    def test_fulfill_request_partial_fulfillment(self):
        from myapp.models import blood_inventory_table, blood_allocation_table
        
        # Set O+ stock to 1 unit (needs 2)
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '1'
        inv_item.save()

        self.client.force_login(self.bb_user)
        response = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(response, '/myapp/bloodbank_home/')
        
        # Verify status is DISPATCHED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'DISPATCHED')
        
        # Verify units_required is NOT reduced from no. of units required
        self.assertEqual(self.req.units_required, '2 Units')
        
        # Verify inventory was deducted to 0
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '0')

        # Verify allocation record
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bloodbank).first()
        self.assertIsNotNone(alloc)
        self.assertEqual(alloc.units_allocated, 1)
        self.assertEqual(alloc.status, 'RESERVED')

        # Verify 1 transfusion record created for partial fulfillment
        from myapp.models import transfusion_table
        txs = transfusion_table.objects.filter(BLOOD_REQUEST=self.req)
        self.assertEqual(txs.count(), 1)

    def test_bloodbank_return_unused_blood_restores_inventory(self):
        from myapp.models import blood_inventory_table, blood_allocation_table, transfusion_table
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '5'
        inv_item.save()

        # Fulfill request (reserves 2 units, available becomes 3)
        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '3')
        self.assertEqual(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).count(), 2)

        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req, status='RESERVED').first()
        self.assertIsNotNone(alloc)

        # Now return unused blood
        response = self.client.post('/myapp/bloodbank_home/', {
            'action': 'return_unused_blood',
            'allocation_id': alloc.id
        })
        self.assertRedirects(response, '/myapp/bloodbank_home/')

        # Inventory must be restored back to 5
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '5')

        # Allocation status is RETURNED
        alloc.refresh_from_db()
        self.assertEqual(alloc.status, 'RETURNED')

        # Request status reopened to APPROVED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'APPROVED')

        # Transfusion records must be removed
        self.assertEqual(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).count(), 0)

    def test_hospital_return_unused_blood_restores_inventory(self):
        from myapp.models import blood_inventory_table, blood_allocation_table, transfusion_table
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '6'
        inv_item.save()

        # Fulfill request
        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '4')
        self.assertEqual(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).count(), 2)

        # Hospital returns blood
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_return_blood/', {
            'request_id': self.req.id,
            'reason': 'Patient condition stabilized, transfusion not required'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Inventory restored
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '6')

        # Allocation returned
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req).first()
        self.assertEqual(alloc.status, 'RETURNED')

        # Transfusion records must be removed
        self.assertEqual(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).count(), 0)

    def test_hospital_transfusion_marks_allocation_used_without_restoring(self):
        from myapp.models import blood_inventory_table, blood_allocation_table
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '6'
        inv_item.save()

        # Fulfill request
        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '4')

        # Hospital performs transfusion
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.req.id,
            'action_type': 'fulfill',
            'donor_id': ['DONOR1'],
            'blood_bag_id': ['BAG1'],
            'quantity': ['350 ml'],
            'staff_name': 'Dr. Test'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Allocation marked USED
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req).first()
        self.assertEqual(alloc.status, 'USED')

        # Inventory remains 4 (permanently used)
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '4')

    def test_timeout_auto_restores_reserved_inventory(self):
        from myapp.models import blood_inventory_table, blood_allocation_table
        from myapp.views import check_and_update_timeouts

        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '5'
        inv_item.save()

        # Fulfill request
        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '3')

        # Expire request
        self.req.required_date = datetime.date.today() - datetime.timedelta(days=1)
        self.req.save()

        check_and_update_timeouts()

        # Inventory restored back to 5
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '5')

        # Allocation status is RETURNED
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req).first()
        self.assertEqual(alloc.status, 'RETURNED')
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'TIMED OUT')

    def test_fulfill_request_zero_stock_fails(self):
        from myapp.models import blood_inventory_table
        
        # Set O+ stock to 0 units
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '0'
        inv_item.save()

        self.client.force_login(self.bb_user)
        response = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(response, '/myapp/bloodbank_home/')
        
        # Verify status is still APPROVED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'APPROVED')
        
        # Verify units_required is unchanged (2 Units)
        self.assertEqual(self.req.units_required, '2 Units')
        
        # Verify stock remains 0
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '0')

    def test_bloodbank_realtime_clock_elements(self):
        self.client.force_login(self.bb_user)
        response = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'bb-realtime-clock')
        self.assertContains(response, 'bb-realtime-date')
        self.assertNotContains(response, 'bb-metric-clock')
        self.assertNotContains(response, 'bb-metric-date')
        self.assertNotContains(response, 'Real-Time Sync')
        self.assertNotContains(response, 'Real-Time Clock')
        self.assertContains(response, 'modal-live-clock')
        self.assertContains(response, 'updateRealTimeClock')

    def test_transfusion_records_draft_and_return_label_filtering(self):
        from myapp.models import blood_inventory_table, transfusion_table
        
        # Set stock and fulfill request from blood bank
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '10'
        inv_item.save()

        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })

        # Create a non-blood-bank transfusion record (e.g. voluntary donor)
        donor_req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='1 Unit',
            location='Ward C',
            description='Donor blood',
            request_status='COMPLETED',
            emergency='no',
            created_at='2026-09-20',
            verified_at='2026-09-20'
        )
        transfusion_table.objects.create(
            BLOOD_REQUEST=donor_req,
            donor_id='DONOR999',
            blood_bag_id='DONOR-BAG-999',
            quantity='350 ml',
            transfusion_date=datetime.date.today(),
            staff_name='Nurse Joy',
            clinical_notes='Completed voluntary donor transfusion'
        )

        # Check hospital dashboard
        self.client.force_login(self.h_user)
        response = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response.status_code, 200)

        tx_records = response.context['transfusion_records']
        # Find blood bank fulfilled record
        bb_tx = [t for t in tx_records if t.BLOOD_REQUEST_id == self.req.id][0]
        self.assertTrue(bb_tx.is_draft)
        self.assertTrue(bb_tx.can_return_to_bb)

        # Find donor fulfilled record
        donor_tx = [t for t in tx_records if t.BLOOD_REQUEST_id == donor_req.id][0]
        self.assertFalse(donor_tx.is_draft)
        self.assertFalse(donor_tx.can_return_to_bb)

        # Response HTML contains Return to Blood Bank only for the blood bank fulfilled request
        self.assertContains(response, 'Draft')
        self.assertContains(response, 'Return to Blood Bank')

    def test_record_transfusion_details_saved_as_draft_and_fulfillment(self):
        from myapp.models import blood_inventory_table, transfusion_table, blood_allocation_table

        # 1. Set stock and fulfill request from blood bank (2 units)
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '10'
        inv_item.save()

        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })

        # Verify 2 draft records created
        drafts = transfusion_table.objects.filter(BLOOD_REQUEST=self.req).order_by('id')
        self.assertEqual(drafts.count(), 2)
        tx_ids = [d.id for d in drafts]
        for d in drafts:
            self.assertEqual(d.donor_id, f"BB-{self.bloodbank.id:03d}")
            self.assertEqual(d.quantity, '1 Unit')
            self.assertTrue(d.clinical_notes.startswith('Draft:'))

        # 2. Hospital views dashboard
        self.client.force_login(self.h_user)
        response = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response.status_code, 200)

        # Verify draft_transfusions attached in context
        eligible = response.context['transfusion_eligible']
        req_item = [r for r in eligible if r.id == self.req.id][0]
        self.assertTrue(req_item.has_drafts)
        self.assertEqual(len(req_item.draft_transfusions), 2)

        # Verify HTML contains draft details elements
        self.assertNotContains(response, 'Saved Draft Transfusion Details')
        self.assertContains(response, f'tx-drafts-data-{self.req.id}')
        self.assertContains(response, 'Saved as Draft')

        # 3. Hospital saves updated draft transfusion details (action_type='save')
        response = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.req.id,
            'action_type': 'save',
            'donor_id': [f"BB-{self.bloodbank.id:03d}", f"BB-{self.bloodbank.id:03d}"],
            'blood_bag_id': [f"BB-BAG-{self.req.id:04d}-01", f"BB-BAG-{self.req.id:04d}-02"],
            'quantity': ['1 Unit', '1 Unit'],
            'staff_name': 'dr john',
            'clinical_notes': 'Transfusion draft verified by hospital'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Verify records updated in-place without duplicating
        updated_drafts = transfusion_table.objects.filter(BLOOD_REQUEST=self.req).order_by('id')
        self.assertEqual(updated_drafts.count(), 2)
        self.assertEqual([d.id for d in updated_drafts], tx_ids)
        for d in updated_drafts:
            self.assertEqual(d.staff_name, 'dr john')
            self.assertTrue(d.clinical_notes.startswith('Draft:'))

        # Request still active (DISPATCHED)
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'DISPATCHED')

        # 4. Hospital marks request as fulfilled (action_type='fulfill')
        response = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.req.id,
            'action_type': 'fulfill',
            'donor_id': [f"BB-{self.bloodbank.id:03d}", f"BB-{self.bloodbank.id:03d}"],
            'blood_bag_id': [f"BB-BAG-{self.req.id:04d}-01", f"BB-BAG-{self.req.id:04d}-02"],
            'quantity': ['1 Unit', '1 Unit'],
            'staff_name': 'dr john',
            'clinical_notes': 'Transfusion completed successfully.'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Request now COMPLETED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'COMPLETED')

        # Allocations marked USED
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req).first()
        self.assertEqual(alloc.status, 'USED')

        # Transfusion records finalized, still 2 (no duplicates!)
        final_txs = transfusion_table.objects.filter(BLOOD_REQUEST=self.req).order_by('id')
        self.assertEqual(final_txs.count(), 2)
        self.assertEqual([d.id for d in final_txs], tx_ids)
        for d in final_txs:
            self.assertEqual(d.clinical_notes, 'Transfusion completed successfully.')

        # In hospital dashboard, now status is Saved (not draft)
        resp2 = self.client.get('/myapp/hospital_dashboard/')
        tx_logs = resp2.context['transfusion_records']
        for tx in tx_logs:
            if tx.BLOOD_REQUEST_id == self.req.id:
                self.assertFalse(tx.is_draft)

    def test_return_individual_donated_unit_to_blood_bank(self):
        from myapp.models import blood_inventory_table, transfusion_table, blood_allocation_table

        # Stock 10 units, fulfill 2 units
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '10'
        inv_item.save()

        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })

        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '8')

        drafts = list(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).order_by('id'))
        self.assertEqual(len(drafts), 2)

        # Hospital returns 1st unit
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_return_blood/', {
            'request_id': self.req.id,
            'transfusion_id': drafts[0].id
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Inventory increased by 1 (8 -> 9)
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '9')

        # Only 1 transfusion record remains
        remaining = list(transfusion_table.objects.filter(BLOOD_REQUEST=self.req))
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].id, drafts[1].id)

        # Now return remaining units
        response2 = self.client.post('/myapp/hospital_return_blood/', {
            'request_id': self.req.id
        })
        self.assertRedirects(response2, '/myapp/hospital_dashboard/')

        # Inventory restored back to 10
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '10')

        # Transfusion records completely removed
        self.assertEqual(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).count(), 0)

        # Request status reset to APPROVED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'APPROVED')

    def test_low_donor_availability_detection_and_bloodbank_supply(self):
        from myapp.models import blood_inventory_table, transfusion_table, blood_allocation_table

        # 1. Setup inventory
        inv_item = blood_inventory_table.objects.get(BLOOD_BANK=self.bloodbank, blood_group='O+')
        inv_item.units_available = '10'
        inv_item.save()

        # 2. Check blood bank view: 0 voluntary donors accepted for self.req (which needs 2 Units)
        self.client.force_login(self.bb_user)
        bb_res = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(bb_res.status_code, 200)

        # Verify low_donor_requests_count in context
        self.assertGreaterEqual(bb_res.context['low_donor_requests_count'], 1)
        pending = bb_res.context['pending_requests']
        req_in_pending = [r for r in pending if r.id == self.req.id][0]
        self.assertTrue(req_in_pending.is_low_donor_availability)
        self.assertEqual(req_in_pending.accepted_donor_count, 0)
        self.assertEqual(req_in_pending.required_units_count, 2)

        # Verify HTML contains 0/2 donor availability, 6 units bank stock, and Supply Blood button
        self.assertContains(bb_res, '0/2')
        self.assertContains(bb_res, '6')
        self.assertContains(bb_res, 'Supply Blood')
        self.assertNotContains(bb_res, 'Supply Blood (Blood Bank)')
        self.assertContains(bb_res, 'Requests')
        self.assertNotContains(bb_res, 'Low Donor Availability')

        # 3. Blood bank supplies blood
        supply_res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(supply_res, '/myapp/bloodbank_home/')

        # 4. Verify request dispatched and stock deducted
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'DISPATCHED')

        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '8')

        # 5. Verify allocation created with low donor availability notes
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req).first()
        self.assertIsNotNone(alloc)
        self.assertEqual(alloc.units_allocated, 2)
        self.assertEqual(alloc.status, 'RESERVED')
        self.assertIn('blood bank inventory', alloc.notes.lower())

        # 6. Verify draft transfusion records created
        drafts = transfusion_table.objects.filter(BLOOD_REQUEST=self.req)
        self.assertEqual(drafts.count(), 2)
        for d in drafts:
            self.assertTrue(d.clinical_notes.startswith('Draft:'))
            self.assertNotIn('Low Donor Availability', d.clinical_notes)

        # 7. Verify hospital dashboard shows fulfilled by blood bank
        self.client.force_login(self.h_user)
        hosp_res = self.client.get('/myapp/hospital_dashboard/')
        self.assertNotContains(hosp_res, 'Supplied by Blood Bank')
        self.assertTrue(any(r.id == self.req.id for r in hosp_res.context['transfusion_eligible']))

    def test_low_donor_availability_filter_and_metric_card(self):
        from myapp.models import donor_response_table, donor_table

        # Request 1: self.req (needs 2 Units, 0 accepted donors) -> Low donor availability
        # Request 2: req_sufficient (needs 1 Unit, 1 accepted donor) -> Sufficient
        d_user = User.objects.create_user(username='d_sufficient_user', password='Password@123', email='dsuff@gmail.com')
        d_group, _ = Group.objects.get_or_create(name='donor')
        d_user.groups.add(d_group)
        d_utab = user_table.objects.create(LOGIN=d_user, name='Suff Donor', email='dsuff@gmail.com', phone=9876543201, role='donor', status='active', created_at=datetime.date.today())
        donor_obj = donor_table.objects.create(LOGIN=d_user, USER=d_utab, dob=datetime.date(1995, 1, 1), blood_group='A+', address='Calicut', eligibility_status='eligible')

        req_suff = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='A+',
            units_required='1 Unit',
            location='Ward A',
            description='Surgery',
            request_status='APPROVED',
            emergency='no',
            created_at='2026-09-24',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )
        donor_response_table.objects.create(
            BLOOD_REQUEST=req_suff,
            DONOR=donor_obj,
            response_status='ACCEPTED',
            response_time='2026-09-24'
        )

        self.client.force_login(self.bb_user)
        bb_res = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(bb_res.status_code, 200)

        # Context checks
        self.assertEqual(bb_res.context['low_donor_requests_count'], 1)
        pending = bb_res.context['pending_requests']
        low_items = [r for r in pending if r.is_low_donor_availability]
        suff_items = [r for r in pending if not r.is_low_donor_availability]
        self.assertEqual(len(low_items), 1)
        self.assertEqual(low_items[0].id, self.req.id)
        self.assertEqual(len(suff_items), 1)
        self.assertEqual(suff_items[0].id, req_suff.id)

        # Verify HTML elements
        self.assertNotContains(bb_res, 'id="bb-filter-low"')
        self.assertContains(bb_res, 'bb-filter-all')
        self.assertContains(bb_res, 'data-is-low="true"')
        self.assertContains(bb_res, 'data-is-low="false"')
        self.assertContains(bb_res, '1/1')



class HospitalBloodBankRegistrationAndInventoryTests(TestCase):
    def test_hospital_registration_with_blood_bank(self):
        from myapp.models import hospitl_table
        response = self.client.post('/myapp/hospital_registration/', {
            'hospital_name': 'Test Hospital BB',
            'license_number': 'LIC-HOSP-BB',
            'address': 'Hospital Street 2',
            'contact_person': 'Dr. Bob',
            'phone': '1234567890',
            'email': 'hosp_bb@gmail.com',
            'username': 'hosp_bb',
            'password': 'Password@123',
            'confirm_password': 'Password@123',
            'has_blood_bank': 'yes'
        })
        self.assertRedirects(response, '/myapp/loginpage/')
        
        # Verify hospitl_table entry has has_blood_bank as 'yes'
        profile = hospitl_table.objects.get(hospital_name='Test Hospital BB')
        self.assertEqual(profile.has_blood_bank, 'yes')

    def test_hospital_dashboard_inventory_view_and_update(self):
        from myapp.models import hospitl_table, blood_banks_table, blood_inventory_table
        
        # Create hospital user
        user = User.objects.create_user(username='hosp_bb_user', password='Password@123', email='hosp_bb2@gmail.com')
        group, _ = Group.objects.get_or_create(name='hospital')
        user.groups.add(group)
        
        u_tab = user_table.objects.create(
            LOGIN=user,
            name='Test Hospital BB 2',
            email='hosp_bb2@gmail.com',
            phone=1234567890,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        
        profile = hospitl_table.objects.create(
            LOGIN=user,
            USER=u_tab,
            hospital_name='Test Hospital BB 2',
            license_number='LIC-HOSP-BB2',
            address='Hospital Street 2',
            contact_person='Dr. Bob',
            phone=1234567890,
            email='hosp_bb2@gmail.com',
            status='active',
            has_blood_bank='yes'
        )

        self.client.force_login(user)
        # GET request to dashboard should auto-initialize blood bank and inventory
        response = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response.status_code, 200)
        
        bb_profile = blood_banks_table.objects.filter(LOGIN=user).first()
        self.assertIsNotNone(bb_profile)
        self.assertEqual(bb_profile.blood_bank_name, 'Test Hospital BB 2 Blood Bank')
        
        inv_item = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group='A+').first()
        self.assertIsNotNone(inv_item)
        self.assertEqual(inv_item.units_available, '0')

        # POST request to update inventory
        response = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'update_hospital_inventory',
            'units_A+': '8',
            'units_O+': '14'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '8')
        
        inv_op = blood_inventory_table.objects.filter(BLOOD_BANK=bb_profile, blood_group='O+').first()
        self.assertEqual(inv_op.units_available, '14')

        # Check real-time clock and sync components in hospital dashboard
        response_after = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response_after.status_code, 200)
        self.assertContains(response_after, 'hospital-bb-realtime-clock')
        self.assertContains(response_after, 'hospital-bb-realtime-date')
        self.assertContains(response_after, 'hospital-overview-bb-clock')
        self.assertContains(response_after, 'hospital-bb-metric-clock')
        self.assertContains(response_after, 'hospital-live-clock')
        self.assertContains(response_after, 'updateHospitalRealTimeClock')

    def test_hospital_without_bloodbank_no_realtime_clock(self):
        from myapp.models import hospitl_table
        user_no_bb = User.objects.create_user(username='hosp_no_bb', password='Password@123', email='no_bb@gmail.com')
        group, _ = Group.objects.get_or_create(name='hospital')
        user_no_bb.groups.add(group)
        
        u_tab = user_table.objects.create(
            LOGIN=user_no_bb,
            name='Hospital No BB',
            email='no_bb@gmail.com',
            phone=1234567890,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        profile = hospitl_table.objects.create(
            LOGIN=user_no_bb,
            USER=u_tab,
            hospital_name='Hospital No BB',
            license_number='LIC-NO-BB',
            address='Hospital Street',
            contact_person='Dr. None',
            phone=1234567890,
            email='no_bb@gmail.com',
            status='active',
            has_blood_bank='no'
        )

        self.client.force_login(user_no_bb)
        response = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'id="hospital-bb-realtime-clock"')
        self.assertNotContains(response, 'id="tab-panel-inventory"')



class PatientDonorProfileEqualityAndBloodRequestTests(TestCase):
    def setUp(self):
        self.client = Client()
        
        # Setup hospital
        self.h_user = User.objects.create_user(username='test_hosp_eq', password='Password@123', email='test_hosp_eq@gmail.com')
        h_group, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(h_group)
        self.h_utab = user_table.objects.create(
            LOGIN=self.h_user,
            name='Equality Test Hospital',
            email='test_hosp_eq@gmail.com',
            phone=9876543210,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user,
            USER=self.h_utab,
            hospital_name='Equality Test Hospital',
            license_number='LIC-EQ-123',
            address='Calicut, Kerala',
            contact_person='Dr. Smith',
            phone=9876543210,
            email='test_hosp_eq@gmail.com',
            status='active'
        )

    def test_donor_creates_blood_request_and_syncs_profiles(self):
        # 1. Register donor
        d_user = User.objects.create_user(username='active_donor_1', password='Password@123', email='active_donor1@gmail.com')
        d_group, _ = Group.objects.get_or_create(name='donor')
        d_user.groups.add(d_group)
        d_utab = user_table.objects.create(
            LOGIN=d_user,
            name='Alice Donor',
            email='active_donor1@gmail.com',
            phone=9876543211,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )
        d_profile = donor_table.objects.create(
            LOGIN=d_user,
            USER=d_utab,
            dob=datetime.date(1995, 5, 15),
            blood_group='B+',
            address='Beach Road, Calicut',
            eligibility_status='eligible'
        )

        self.client.force_login(d_user)

        # GET donor_home contains hospitals and modal triggers
        response = self.client.get('/myapp/donor_home/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('hospitals', response.context)
        self.assertContains(response, 'createBloodRequestModal')

        # Submit blood request as donor
        response = self.client.post('/myapp/patient_blood_request/', {
            'patient_name': 'Alice Donor',
            'age': '30',
            'blood_group': 'B+',
            'units_required': '2 Units',
            'hospital': self.hospital.id,
            'location': 'Beach Road, Calicut',
            'required_date': (datetime.date.today() + datetime.timedelta(days=2)).strftime('%Y-%m-%d'),
            'description': 'Urgent requirement for surgical procedure'
        })
        self.assertRedirects(response, '/myapp/donor_home/')

        # Verify blood request was created
        req = blood_requests_table.objects.filter(blood_group='B+', units_required='2 Units').first()
        self.assertIsNotNone(req)
        self.assertEqual(req.patient_name, 'Alice Donor')
        self.assertEqual(req.request_status, 'PENDING')

        # Verify patient profile was automatically created and synced
        p_profile = patient_table.objects.filter(LOGIN=d_user).first()
        self.assertIsNotNone(p_profile)
        self.assertEqual(p_profile.blood_group, d_profile.blood_group)
        self.assertEqual(p_profile.address, d_profile.address)

    def test_patient_creates_blood_request_and_syncs_profiles(self):
        # 1. Register patient
        p_user = User.objects.create_user(username='active_patient_1', password='Password@123', email='active_patient1@gmail.com')
        p_group, _ = Group.objects.get_or_create(name='patient')
        p_user.groups.add(p_group)
        p_utab = user_table.objects.create(
            LOGIN=p_user,
            name='Bob Patient',
            email='active_patient1@gmail.com',
            phone=9876543212,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        p_profile = patient_table.objects.create(
            LOGIN=p_user,
            USER=p_utab,
            HOSPITAL=self.hospital,
            name='Bob Patient',
            dob=datetime.date(1998, 8, 20),
            blood_group='O+',
            address='Main Street, Calicut'
        )

        self.client.force_login(p_user)

        # GET patient_home contains hospitals and modal triggers
        response = self.client.get('/myapp/patient_home/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('hospitals', response.context)
        self.assertContains(response, 'createBloodRequestModal')

        # Submit blood request as patient
        response = self.client.post('/myapp/patient_blood_request/', {
            'patient_name': 'Bob Patient',
            'age': '27',
            'blood_group': 'O+',
            'units_required': '3 Units',
            'hospital': self.hospital.id,
            'location': 'Main Street, Calicut',
            'required_date': (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d'),
            'description': 'Accident trauma transfusion needed'
        })
        self.assertRedirects(response, '/myapp/patient_home/')

        # Verify blood request was created
        req = blood_requests_table.objects.filter(blood_group='O+', units_required='3 Units').first()
        self.assertIsNotNone(req)
        self.assertEqual(req.patient_name, 'Bob Patient')
        self.assertEqual(req.request_status, 'PENDING')

        # Verify donor profile was automatically created and synced
        d_profile = donor_table.objects.filter(LOGIN=p_user).first()
        self.assertIsNotNone(d_profile)
        self.assertEqual(d_profile.blood_group, p_profile.blood_group)
        self.assertEqual(d_profile.address, p_profile.address)

    def test_edit_profile_syncs_both_tables_equally(self):
        user = User.objects.create_user(username='dual_user', password='Password@123', email='dual@gmail.com')
        group_p, _ = Group.objects.get_or_create(name='patient')
        group_d, _ = Group.objects.get_or_create(name='donor')
        user.groups.add(group_p, group_d)

        utab = user_table.objects.create(
            LOGIN=user,
            name='Original Name',
            email='dual@gmail.com',
            phone=9876543213,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )
        patient = patient_table.objects.create(
            LOGIN=user,
            USER=utab,
            HOSPITAL=self.hospital,
            name='Original Name',
            dob=datetime.date(1990, 1, 1),
            blood_group='A+',
            address='Old Address'
        )
        donor = donor_table.objects.create(
            LOGIN=user,
            USER=utab,
            dob=datetime.date(1990, 1, 1),
            blood_group='A+',
            address='Old Address',
            eligibility_status='eligible'
        )

        self.client.force_login(user)

        # Edit profile with new details
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'Updated Equal Name',
            'email': 'updated_dual@gmail.com',
            'phone': '9123456789',
            'blood_group': 'AB+',
            'address': 'New Equal Street 42',
            'last_donation': '2026-01-01'
        })
        self.assertRedirects(response, '/myapp/donor_home/')

        # Refresh from database and verify complete equality across all tables
        utab.refresh_from_db()
        patient.refresh_from_db()
        donor.refresh_from_db()

        self.assertEqual(utab.name, 'Updated Equal Name')
        self.assertEqual(utab.email, 'updated_dual@gmail.com')
        self.assertEqual(utab.phone, 9123456789)

        self.assertEqual(patient.name, 'Updated Equal Name')
        self.assertEqual(patient.blood_group, 'AB+')
        self.assertEqual(patient.address, 'New Equal Street 42')

        self.assertEqual(donor.blood_group, 'AB+')
        self.assertEqual(donor.address, 'New Equal Street 42')
        self.assertEqual(donor.last_donation_date, datetime.date(2026, 1, 1))


class HospitalAssignDonorAndDonorDetailsTests(TestCase):
    def setUp(self):
        self.client = Client()
        
        # Setup hospital
        self.h_user = User.objects.create_user(username='hosp_assign_user', password='Password@123', email='hosp_assign@gmail.com')
        h_group, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(h_group)
        self.h_utab = user_table.objects.create(
            LOGIN=self.h_user,
            name='Assign Test Hospital',
            email='hosp_assign@gmail.com',
            phone=9876543210,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user,
            USER=self.h_utab,
            hospital_name='Assign Test Hospital',
            license_number='LIC-ASSIGN-99',
            address='Calicut Medical Road',
            contact_person='Dr. Adams',
            phone=9876543210,
            email='hosp_assign@gmail.com',
            status='active'
        )

        # Setup donor
        self.d_user = User.objects.create_user(username='donor_assign_user', password='Password@123', email='donor_assign@gmail.com')
        d_group, _ = Group.objects.get_or_create(name='donor')
        self.d_user.groups.add(d_group)
        self.d_utab = user_table.objects.create(
            LOGIN=self.d_user,
            name='David Volunteer',
            email='david_volunteer@gmail.com',
            phone=9876543299,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.d_user,
            USER=self.d_utab,
            dob=datetime.date(1996, 5, 15),
            blood_group='O+',
            address='123 Donor St, Calicut',
            last_donation_date=datetime.date(2026, 1, 10),
            eligibility_status='eligible'
        )

        # Setup patient request
        self.p_user = User.objects.create_user(username='patient_assign_user', password='Password@123', email='patient_assign@gmail.com')
        p_group, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(p_group)
        self.p_utab = user_table.objects.create(
            LOGIN=self.p_user,
            name='Patient Peter',
            email='patient_peter@gmail.com',
            phone=9876543288,
            role='patient',
            status='active',
            created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user,
            USER=self.p_utab,
            HOSPITAL=self.hospital,
            name='Patient Peter',
            dob=datetime.date(2000, 1, 1),
            blood_group='O+',
            address='City Center'
        )
        self.blood_req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='2 Units',
            location='Ward 3B',
            description='Urgent Surgery',
            request_status='APPROVED',
            emergency='no',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            patient_name='Patient Peter',
            age=26,
            required_date=datetime.date.today()
        )

        from myapp.models import donor_response_table
        self.donor_response = donor_response_table.objects.create(
            DONOR=self.donor,
            BLOOD_REQUEST=self.blood_req,
            response_status='ACCEPTED',
            response_time='2026-09-01 12:00'
        )

    def test_hospital_dashboard_displays_donor_details_and_assigns_donor(self):
        from myapp.models import donor_response_table
        self.client.force_login(self.h_user)

        # GET dashboard
        response = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'David Volunteer')
        self.assertContains(response, 'assignDonorModal')
        self.assertContains(response, 'openAssignDonorModal')

        # Check donor_age calculated
        accepted_list = response.context['accepted_donors_list']
        self.assertEqual(len(accepted_list), 1)
        resp_item = accepted_list[0]
        self.assertIsNotNone(resp_item.donor_age)
        self.assertNotEqual(resp_item.donor_age, 'N/A')

        # POST action assign_donor
        response = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'assign_donor',
            'response_id': self.donor_response.id
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Verify status is updated to ASSIGNED
        self.donor_response.refresh_from_db()
        self.assertEqual(self.donor_response.response_status, 'ASSIGNED')

        # Verify blood request remains APPROVED and is NOT prematurely marked as COMPLETED
        self.blood_req.refresh_from_db()
        self.assertEqual(self.blood_req.request_status, 'APPROVED')

        # Verify donor is NOT removed from accepted donors list in hospital dashboard
        hosp_resp = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(len(hosp_resp.context['accepted_donors_list']), 1)
        self.assertEqual(hosp_resp.context['accepted_donors_list'][0].response_status, 'ASSIGNED')
        self.assertEqual(hosp_resp.context['assigned_donors_count'], 1)
        self.assertEqual(hosp_resp.context['pending_assignment_count'], 0)
        self.assertContains(hosp_resp, 'Assigned Donors')
        self.assertContains(hosp_resp, 'View Details')

        # Verify donor is NOT removed from accepted responses in patient tracking
        self.client.force_login(self.p_user)
        p_res = self.client.get('/myapp/patient_home/')
        self.assertEqual(p_res.status_code, 200)
        p_req = p_res.context['my_requests'][0]
        self.assertEqual(p_req.accepted_count, 1)
        self.assertEqual(len(p_req.accepted_responses), 1)
        self.assertEqual(p_req.accepted_responses[0].response_status, 'ASSIGNED')
        self.assertEqual(p_req.request_status, 'APPROVED')
        self.assertContains(p_res, 'Assigned by Hospital')
        self.assertContains(p_res, 'timeline-badge pending" id="timeline-badge-5"')
        self.assertContains(p_res, 'Waiting for hospital completion confirmation & transfusion recording.')

        # Verify donor is also retained in donor tracking view (when donor also has personal requests)
        from myapp.models import patient_table
        d_patient = patient_table.objects.create(
            LOGIN=self.d_user,
            USER=self.d_utab,
            HOSPITAL=self.hospital,
            name='David Volunteer Patient',
            dob=datetime.date(1996, 5, 15),
            blood_group='O+',
            address='123 Donor St, Calicut'
        )
        d_req_obj = blood_requests_table.objects.create(
            PATIENT=d_patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='1 Unit',
            location='Ward 1',
            description='Test',
            request_status='APPROVED',
            emergency='no',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            patient_name='David Volunteer Patient',
            age=28,
            required_date=datetime.date.today()
        )
        donor_response_table.objects.create(
            DONOR=self.donor,
            BLOOD_REQUEST=d_req_obj,
            response_status='ASSIGNED',
            response_time='2026-09-01 13:00'
        )
        self.client.force_login(self.d_user)
        d_res = self.client.get('/myapp/donor_home/')
        self.assertEqual(d_res.status_code, 200)
        d_req = d_res.context['my_requests'][0]
        self.assertEqual(d_req.accepted_count, 1)
        self.assertEqual(len(d_req.accepted_responses), 1)
        self.assertEqual(d_req.accepted_responses[0].response_status, 'ASSIGNED')
        self.assertContains(d_res, 'Assigned by Hospital')

        # Transfusion details draft saved (action_type='save') -> Request remains APPROVED
        self.client.force_login(self.h_user)
        draft_res = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.blood_req.id,
            'donor_id': str(self.donor.id),
            'blood_bag_id': 'BAG-2026-001',
            'quantity': '350 ml',
            'staff_name': 'Dr. Test Staff',
            'clinical_notes': 'Transfusion initial unit',
            'action_type': 'save'
        })
        self.assertRedirects(draft_res, '/myapp/hospital_dashboard/')
        self.blood_req.refresh_from_db()
        self.assertEqual(self.blood_req.request_status, 'APPROVED')

        # Hospital staff clicks "Mark Request as Fulfilled" (action_type='fulfill') -> Request marked as COMPLETED
        fulfill_res = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.blood_req.id,
            'donor_id': str(self.donor.id),
            'blood_bag_id': 'BAG-2026-002',
            'quantity': '350 ml',
            'staff_name': 'Dr. Test Staff',
            'clinical_notes': 'Transfusion completed and request marked fulfilled',
            'action_type': 'fulfill'
        })
        self.assertRedirects(fulfill_res, '/myapp/hospital_dashboard/')

        self.blood_req.refresh_from_db()
        self.assertEqual(self.blood_req.request_status, 'COMPLETED')

        # Hospital view confirms request marked as FULFILLED
        hosp_res_final = self.client.get('/myapp/hospital_dashboard/')
        self.assertContains(hosp_res_final, 'FULFILLED')
        self.assertContains(hosp_res_final, 'Mark Request as Fulfilled')

        # Patient view confirms request marked as Fulfilled in tracking
        self.client.force_login(self.p_user)
        p_res_final = self.client.get('/myapp/patient_home/')
        self.assertEqual(p_res_final.status_code, 200)
        self.assertContains(p_res_final, 'Fulfilled')
        self.assertContains(p_res_final, 'Medical facility confirmed transfusion fulfillment.')
        self.assertEqual(p_res_final.context['my_requests'][0].request_status, 'COMPLETED')

        # Donor view confirms request marked as Fulfilled
        self.client.force_login(self.d_user)
        d_res_final = self.client.get('/myapp/donor_home/')
        self.assertEqual(d_res_final.status_code, 200)
        self.assertContains(d_res_final, 'Fulfilled')


class UsernameUniquenessValidationTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Seed an existing user
        self.existing_user = User.objects.create_user(
            username='global_unique_user',
            password='Password@123',
            email='global_user@test.com'
        )

        # Create a hospital for patient registration tests
        h_user = User.objects.create_user(
            username='hosp_for_unique_test',
            password='Password@123',
            email='hosp_unique@test.com'
        )
        h_user_tab = user_table.objects.create(
            LOGIN=h_user,
            name='Unique Test Hospital',
            email='hosp_unique@test.com',
            phone=9876543210,
            role='hospital',
            status='active',
            created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=h_user,
            USER=h_user_tab,
            hospital_name='Unique Test Hospital',
            license_number='LIC_UNQ_1',
            address='Unique Address',
            contact_person='Dr. Unique',
            phone=9876543210,
            email='hosp_unique@test.com',
            status='active'
        )

    def test_donor_registration_duplicate_username_fails(self):
        # Exact match
        response = self.client.post('/myapp/donor_registration/', {
            'full_name': 'Donor Duplicate Test',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'new_donor@test.com',
            'address': '123 Test St',
            'last_donation': '',
            'username': 'global_unique_user',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username is already taken!")

        # Case-insensitive match
        response = self.client.post('/myapp/donor_registration/', {
            'full_name': 'Donor Duplicate Test Case',
            'dob': '2000-01-01',
            'blood_group': 'O+',
            'gender': 'Male',
            'phone': '9876543210',
            'email': 'new_donor2@test.com',
            'address': '123 Test St',
            'last_donation': '',
            'username': 'Global_Unique_User',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username is already taken!")

    def test_patient_registration_duplicate_username_fails(self):
        response = self.client.post('/myapp/patient_registration/', {
            'full_name': 'Patient Duplicate Test',
            'dob': '2000-01-01',
            'gender': 'Female',
            'blood_group': 'A+',
            'phone': '9876543210',
            'email': 'new_patient@test.com',
            'address': '456 Patient St',
            'hospital': self.hospital.id,
            'username': 'global_unique_user',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username is already taken!")

        # Case-insensitive
        response = self.client.post('/myapp/patient_registration/', {
            'full_name': 'Patient Duplicate Test',
            'dob': '2000-01-01',
            'gender': 'Female',
            'blood_group': 'A+',
            'phone': '9876543210',
            'email': 'new_patient2@test.com',
            'address': '456 Patient St',
            'hospital': self.hospital.id,
            'username': 'GLOBAL_UNIQUE_USER',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username is already taken!")

    def test_hospital_registration_duplicate_username_fails(self):
        response = self.client.post('/myapp/hospital_registration/', {
            'hospital_name': 'Duplicate Hospital',
            'license_number': 'LIC_DUP_1',
            'address': 'Hospital Road',
            'contact_person': 'Dr. Dup',
            'phone': '9876543210',
            'email': 'new_hosp@test.com',
            'username': 'GLOBAL_UNIQUE_USER',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username is already taken!")

    def test_bloodbank_registration_duplicate_username_fails(self):
        response = self.client.post('/myapp/bloodbank_registration/', {
            'bloodbank_name': 'Duplicate Bank',
            'license_number': 'LIC_BB_DUP',
            'contact_person': 'Bank Manager',
            'address': 'Bank St',
            'phone': '9876543210',
            'email': 'new_bank@test.com',
            'username': 'global_unique_user',
            'password': 'Password@123',
            'confirm_password': 'Password@123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username is already taken!")

    def test_edit_profile_duplicate_username_fails(self):
        # Create user to edit
        user2 = User.objects.create_user(
            username='user_to_edit',
            password='Password@123',
            email='edit_user@test.com'
        )
        group, _ = Group.objects.get_or_create(name='donor')
        user2.groups.add(group)
        u_tab = user_table.objects.create(
            LOGIN=user2,
            name='User To Edit',
            email='edit_user@test.com',
            phone=9876543210,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )
        donor_table.objects.create(
            LOGIN=user2,
            USER=u_tab,
            dob=datetime.date(2000, 1, 1),
            blood_group='O+',
            address='123 St',
            eligibility_status='eligible'
        )

        self.client.force_login(user2)
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'User To Edit',
            'email': 'edit_user@test.com',
            'phone': '9876543210',
            'blood_group': 'O+',
            'address': '123 St',
            'username': 'Global_Unique_User'
        })
        # Should redirect with error
        self.assertRedirects(response, '/myapp/donor_home/')
        user2.refresh_from_db()
        self.assertEqual(user2.username, 'user_to_edit')


class BloodRequestDeletionAndListingTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Create hospital
        hosp_user = User.objects.create_user(username='testhospital', password='Password@123', email='hosp@test.com')
        group_hosp, _ = Group.objects.get_or_create(name='hospital')
        hosp_user.groups.add(group_hosp)
        u_hosp = user_table.objects.create(
            LOGIN=hosp_user, name='City Hospital', email='hosp@test.com', phone=9876543210, role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hospital_user = hosp_user
        self.hospital = hospitl_table.objects.create(
            LOGIN=hosp_user, USER=u_hosp, hospital_name='City Hospital', license_number='LIC123', address='Hospital Road', contact_person='Dr. John', phone=9876543210, email='hosp@test.com', status='active'
        )

        # Create donor user 1
        self.donor_user1 = User.objects.create_user(username='donor1', password='Password@123', email='donor1@test.com')
        group_donor, _ = Group.objects.get_or_create(name='donor')
        self.donor_user1.groups.add(group_donor)
        self.u_donor1 = user_table.objects.create(
            LOGIN=self.donor_user1, name='Donor One', email='donor1@test.com', phone=9876543211, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor_profile1 = donor_table.objects.create(
            LOGIN=self.donor_user1, USER=self.u_donor1, dob=datetime.date(1995, 5, 5), blood_group='A+', address='Street 1', eligibility_status='eligible'
        )

        # Create donor user 2
        self.donor_user2 = User.objects.create_user(username='donor2', password='Password@123', email='donor2@test.com')
        self.donor_user2.groups.add(group_donor)
        self.u_donor2 = user_table.objects.create(
            LOGIN=self.donor_user2, name='Donor Two', email='donor2@test.com', phone=9876543212, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor_profile2 = donor_table.objects.create(
            LOGIN=self.donor_user2, USER=self.u_donor2, dob=datetime.date(1996, 6, 6), blood_group='B+', address='Street 2', eligibility_status='eligible'
        )

        # Create patient record for donor 1
        self.patient_rec1 = patient_table.objects.create(
            LOGIN=self.donor_user1,
            USER=self.u_donor1,
            HOSPITAL=self.hospital,
            name='Donor Patient 1',
            blood_group='A+',
            address='Street 1'
        )

        # Create patient record for donor 2
        self.patient_rec2 = patient_table.objects.create(
            LOGIN=self.donor_user2,
            USER=self.u_donor2,
            HOSPITAL=self.hospital,
            name='Donor Patient 2',
            blood_group='B+',
            address='Street 2'
        )

    def test_delete_pending_blood_request_success_donor(self):
        # Create pending request for donor 1
        req = blood_requests_table.objects.create(
            PATIENT=self.patient_rec1,
            HOSPITAL=self.hospital,
            patient_name='Patient 1',
            blood_group='A+',
            units_required='2',
            emergency='yes',
            description='Surgery',
            location='Hospital Road',
            request_status='PENDING',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )
        req_id = req.id

        self.client.force_login(self.donor_user1)
        response = self.client.post('/myapp/delete_blood_request/', {'request_id': req_id})
        self.assertRedirects(response, '/myapp/donor_home/?tab=myrequests')
        self.assertFalse(blood_requests_table.objects.filter(id=req_id).exists())

    def test_delete_pending_blood_request_success_patient(self):
        # Create patient user
        pat_user = User.objects.create_user(username='pat1', password='Password@123', email='pat1@test.com')
        group_pat, _ = Group.objects.get_or_create(name='patient')
        pat_user.groups.add(group_pat)
        u_pat = user_table.objects.create(
            LOGIN=pat_user, name='Patient User', email='pat1@test.com', phone=9876543213, role='patient', status='active', created_at=datetime.date.today()
        )
        patient_rec = patient_table.objects.create(
            LOGIN=pat_user, USER=u_pat, HOSPITAL=self.hospital, name='Patient User', blood_group='O-', address='Patient Address'
        )
        req = blood_requests_table.objects.create(
            PATIENT=patient_rec,
            HOSPITAL=self.hospital,
            patient_name='Patient User',
            blood_group='O-',
            units_required='1',
            emergency='no',
            description='Transfusion',
            location='Hospital Road',
            request_status='PENDING',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=3)
        )

        self.client.force_login(pat_user)
        response = self.client.post('/myapp/delete_blood_request/', {'request_id': req.id})
        self.assertRedirects(response, '/myapp/patient_home/?tab=myrequests')
        self.assertFalse(blood_requests_table.objects.filter(id=req.id).exists())

    def test_delete_approved_blood_request_forbidden(self):
        # Approved blood request cannot be deleted
        req = blood_requests_table.objects.create(
            PATIENT=self.patient_rec1,
            HOSPITAL=self.hospital,
            patient_name='Patient 1',
            blood_group='A+',
            units_required='2',
            emergency='yes',
            description='Surgery',
            location='Hospital Road',
            request_status='APPROVED',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )
        self.client.force_login(self.donor_user1)
        response = self.client.post('/myapp/delete_blood_request/', {'request_id': req.id})
        self.assertRedirects(response, '/myapp/donor_home/?tab=myrequests')
        self.assertTrue(blood_requests_table.objects.filter(id=req.id).exists())

    def test_delete_other_user_request_forbidden(self):
        # Donor 1 tries to delete Donor 2's request
        req2 = blood_requests_table.objects.create(
            PATIENT=self.patient_rec2,
            HOSPITAL=self.hospital,
            patient_name='Patient 2',
            blood_group='B+',
            units_required='1',
            emergency='no',
            description='Routine',
            location='Hospital Road',
            request_status='PENDING',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )
        self.client.force_login(self.donor_user1)
        response = self.client.post('/myapp/delete_blood_request/', {'request_id': req2.id})
        self.assertRedirects(response, '/myapp/donor_home/?tab=myrequests')
        self.assertTrue(blood_requests_table.objects.filter(id=req2.id).exists())

    def test_donor_home_my_requests_multiple_listed(self):
        # Create 2 requests for donor 1: one pending, one approved
        req_pending = blood_requests_table.objects.create(
            PATIENT=self.patient_rec1,
            HOSPITAL=self.hospital,
            patient_name='First Patient',
            blood_group='A+',
            units_required='2',
            emergency='yes',
            description='First Request Detail',
            location='Hospital Road',
            request_status='PENDING',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )
        req_approved = blood_requests_table.objects.create(
            PATIENT=self.patient_rec1,
            HOSPITAL=self.hospital,
            patient_name='Second Patient',
            blood_group='A+',
            units_required='3',
            emergency='yes',
            description='Second Request Detail',
            location='Hospital Road',
            request_status='APPROVED',
            created_at='2026-09-09 11:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=1)
        )

        self.client.force_login(self.donor_user1)
        response = self.client.get('/myapp/donor_home/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('my_requests', response.context)
        my_reqs = list(response.context['my_requests'])
        self.assertEqual(len(my_reqs), 2)
        self.assertContains(response, 'First Request Detail')
        self.assertContains(response, 'Second Request Detail')
        self.assertContains(response, 'Delete Request')

    def test_patient_cannot_mark_request_as_fulfilled(self):
        pat_user = User.objects.create_user(username='pat_complete', password='Password@123', email='pat_c@test.com')
        group_pat, _ = Group.objects.get_or_create(name='patient')
        pat_user.groups.add(group_pat)
        u_pat = user_table.objects.create(
            LOGIN=pat_user, name='Patient Complete', email='pat_c@test.com', phone=9876543299, role='patient', status='active', created_at=datetime.date.today()
        )
        patient_rec = patient_table.objects.create(
            LOGIN=pat_user, USER=u_pat, HOSPITAL=self.hospital, name='Patient Complete', blood_group='A+', address='Patient Address'
        )
        req = blood_requests_table.objects.create(
            PATIENT=patient_rec,
            HOSPITAL=self.hospital,
            patient_name='Patient Complete',
            blood_group='A+',
            units_required='2 Units',
            emergency='no',
            description='Post-op blood',
            location='Hospital Road',
            request_status='APPROVED',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=1)
        )

        self.client.force_login(pat_user)
        # Attempt to mark fulfilled by patient -> should be denied
        response = self.client.post('/myapp/complete_blood_request/', {'request_id': req.id})
        self.assertRedirects(response, '/myapp/patient_home/?tab=myrequests')
        
        req.refresh_from_db()
        self.assertEqual(req.request_status, 'APPROVED')  # Not completed

        # Verify patient page does NOT contain fulfillment button or modal
        home_res = self.client.get('/myapp/patient_home/')
        self.assertNotContains(home_res, 'id="myreq-det-complete-btn"')
        self.assertNotContains(home_res, 'id="timeline-complete-btn"')
        self.assertNotContains(home_res, 'id="completeRequestModal"')

    def test_donor_cannot_mark_request_as_fulfilled(self):
        req = blood_requests_table.objects.create(
            PATIENT=self.patient_rec1,
            HOSPITAL=self.hospital,
            patient_name='Donor User Request',
            blood_group='A+',
            units_required='1 Unit',
            emergency='no',
            description='Surgery recovery',
            location='Hospital Road',
            request_status='APPROVED',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )

        self.client.force_login(self.donor_user1)
        # Attempt to mark fulfilled by donor -> should be denied
        response = self.client.post('/myapp/complete_blood_request/', {'request_id': req.id})
        self.assertRedirects(response, '/myapp/donor_home/?tab=myrequests')

        req.refresh_from_db()
        self.assertEqual(req.request_status, 'APPROVED')  # Not completed

        # Verify donor page does NOT contain fulfillment button or modal
        home_res = self.client.get('/myapp/donor_home/')
        self.assertNotContains(home_res, 'id="myreq-det-complete-btn"')
        self.assertNotContains(home_res, 'id="timeline-complete-btn"')
        self.assertNotContains(home_res, 'id="completeRequestModal"')

    def test_hospital_can_mark_request_as_fulfilled(self):
        req = blood_requests_table.objects.create(
            PATIENT=self.patient_rec1,
            HOSPITAL=self.hospital,
            patient_name='Hospital Fulfilled Test',
            blood_group='A+',
            units_required='1 Unit',
            emergency='no',
            description='Hospital fulfillment test',
            location='Hospital Road',
            request_status='APPROVED',
            created_at='2026-09-09 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )

        self.client.force_login(self.hospital_user)
        response = self.client.post('/myapp/complete_blood_request/', {'request_id': req.id})
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        req.refresh_from_db()
        self.assertEqual(req.request_status, 'COMPLETED')


class LocationUtilsTests(TestCase):
    def setUp(self):
        self.hospital_group, _ = Group.objects.get_or_create(name='hospital')
        self.bb_group, _ = Group.objects.get_or_create(name='bloodbank')
        self.donor_group, _ = Group.objects.get_or_create(name='donor')

        # Create hospital in Kozhikode
        h_user1 = User.objects.create_user(username='hosp_calicut', password='Password@123', email='hosp1@test.com')
        h_user1.groups.add(self.hospital_group)
        u_h1 = user_table.objects.create(LOGIN=h_user1, name='Calicut Beach Hospital', email='hosp1@test.com', phone=9876543211, role='hospital', status='active', created_at=datetime.date.today())
        self.hosp_calicut = hospitl_table.objects.create(LOGIN=h_user1, USER=u_h1, hospital_name='Calicut Beach Hospital', license_number='LIC101', address='Kozhikode, Kerala', contact_person='Dr. Nair', phone=9876543211, email='hosp1@test.com', status='active')

        # Create hospital in Kochi / Ernakulam
        h_user2 = User.objects.create_user(username='hosp_kochi', password='Password@123', email='hosp2@test.com')
        h_user2.groups.add(self.hospital_group)
        u_h2 = user_table.objects.create(LOGIN=h_user2, name='Kochi General Hospital', email='hosp2@test.com', phone=9876543212, role='hospital', status='active', created_at=datetime.date.today())
        self.hosp_kochi = hospitl_table.objects.create(LOGIN=h_user2, USER=u_h2, hospital_name='Kochi General Hospital', license_number='LIC102', address='Ernakulam, Kochi', contact_person='Dr. Menon', phone=9876543212, email='hosp2@test.com', status='active')

        # Create Blood Bank in Kozhikode
        bb_user1 = User.objects.create_user(username='bb_calicut', password='Password@123', email='bb1@test.com')
        bb_user1.groups.add(self.bb_group)
        u_bb1 = user_table.objects.create(LOGIN=bb_user1, name='Calicut Blood Bank', email='bb1@test.com', phone=9876543213, role='bloodbank', status='active', created_at=datetime.date.today())
        self.bb_calicut = blood_banks_table.objects.create(LOGIN=bb_user1, blood_bank_name='Calicut Central Blood Bank', license_number='BBLIC1', address='Mavoor Road, Kozhikode', contact_person='Officer Roy', phone=9876543213, email='bb1@test.com', status='active')

        # Create Donors
        d_user1 = User.objects.create_user(username='donor_calicut', password='Password@123', email='d1@test.com')
        d_user1.groups.add(self.donor_group)
        u_d1 = user_table.objects.create(LOGIN=d_user1, name='Calicut Donor', email='d1@test.com', phone=9876543214, role='donor', status='active', created_at=datetime.date.today())
        self.donor_calicut = donor_table.objects.create(LOGIN=d_user1, USER=u_d1, blood_group='O+', dob=datetime.date(1995, 1, 1), address='Kozhikode, Kerala', last_donation_date='2026-01-01', eligibility_status='eligible')

    def test_haversine_distance_calculation(self):
        from myapp.location_utils import haversine_distance
        # Kozhikode to Ernakulam is ~135-155 km in straight line
        dist = haversine_distance(11.2588, 75.7804, 9.9816, 76.2999)
        self.assertGreater(dist, 130)
        self.assertLess(dist, 160)

    def test_calculate_distance_km(self):
        from myapp.location_utils import calculate_distance_km
        dist_same = calculate_distance_km('Kozhikode', 'Kozhikode')
        self.assertEqual(dist_same, 0.0)

        dist_diff = calculate_distance_km('Kozhikode', 'Kochi')
        self.assertGreater(dist_diff, 100)

    def test_calculate_distance_fallback_no_crash(self):
        from myapp.location_utils import calculate_distance_km
        # Unknown or custom addresses should resolve gracefully without exceptions
        dist = calculate_distance_km('Unknown Villa 42, XYZ Nagar', 'Kozhikode, Kerala')
        self.assertIsInstance(dist, float)
        self.assertGreaterEqual(dist, 0.0)

    def test_format_distance_str(self):
        from myapp.location_utils import format_distance_str
        self.assertEqual(format_distance_str(0.5), '500 m away')
        self.assertEqual(format_distance_str(0.0), '0 m away')
        self.assertEqual(format_distance_str(2.4), '2.4 km away')
        self.assertEqual(format_distance_str(15.8), '15.8 km away')

    def test_blood_compatibility_matrix(self):
        from myapp.location_utils import is_blood_compatible, get_compatible_donor_groups
        # O- is universal donor (can donate to everyone)
        all_groups = ['O-', 'O+', 'A-', 'A+', 'B-', 'B+', 'AB-', 'AB+']
        for group in all_groups:
            self.assertTrue(is_blood_compatible('O-', group), f"O- should be compatible donor for recipient {group}")

        # AB+ is universal recipient (can receive from everyone)
        for group in all_groups:
            self.assertTrue(is_blood_compatible(group, 'AB+'), f"{group} should be compatible donor for recipient AB+")

        # AB+ can only donate to AB+
        self.assertTrue(is_blood_compatible('AB+', 'AB+'))
        self.assertFalse(is_blood_compatible('AB+', 'A+'))
        self.assertFalse(is_blood_compatible('AB+', 'O+'))

        # O+ can donate to O+, A+, B+, AB+
        self.assertTrue(is_blood_compatible('O+', 'O+'))
        self.assertTrue(is_blood_compatible('O+', 'A+'))
        self.assertTrue(is_blood_compatible('O+', 'B+'))
        self.assertTrue(is_blood_compatible('O+', 'AB+'))
        self.assertFalse(is_blood_compatible('O+', 'O-'))
        self.assertFalse(is_blood_compatible('O+', 'A-'))

        # get_compatible_donor_groups for B+
        donors_for_b_plus = get_compatible_donor_groups('B+')
        self.assertEqual(set(donors_for_b_plus), {'O-', 'O+', 'B-', 'B+'})

    def test_get_nearest_hospitals(self):
        from myapp.location_utils import get_nearest_hospitals
        # From Kozhikode, Calicut Beach Hospital should be ranked closest
        ranked = get_nearest_hospitals('Kozhikode, Kerala', limit=10)
        self.assertGreaterEqual(len(ranked), 2)
        self.assertEqual(ranked[0]['hospital'].id, self.hosp_calicut.id)
        self.assertLess(ranked[0]['distance_km'], ranked[1]['distance_km'])

    def test_get_nearest_blood_banks(self):
        from myapp.location_utils import get_nearest_blood_banks
        ranked = get_nearest_blood_banks('Kozhikode', limit=5)
        self.assertGreaterEqual(len(ranked), 1)
        self.assertEqual(ranked[0]['blood_bank'].id, self.bb_calicut.id)

    def test_get_nearest_donors_with_compatibility(self):
        from myapp.location_utils import get_nearest_donors
        # Donor is O+, recipient is AB+ (compatible)
        ranked = get_nearest_donors('Kozhikode', blood_group='AB+', limit=5)
        self.assertGreaterEqual(len(ranked), 1)
        self.assertEqual(ranked[0]['donor'].id, self.donor_calicut.id)
        self.assertTrue(ranked[0]['is_compatible'])


class ApiNearbyFacilitiesTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.hospital_group, _ = Group.objects.get_or_create(name='hospital')
        self.bb_group, _ = Group.objects.get_or_create(name='bloodbank')

        h_user = User.objects.create_user(username='hosp_api', password='Password@123', email='hapi@test.com')
        h_user.groups.add(self.hospital_group)
        u_h = user_table.objects.create(LOGIN=h_user, name='API Hospital', email='hapi@test.com', phone=9876543211, role='hospital', status='active', created_at=datetime.date.today())
        self.hosp = hospitl_table.objects.create(LOGIN=h_user, USER=u_h, hospital_name='API Hospital', license_number='LICAPI1', address='Kozhikode, Kerala', contact_person='Dr. Test', phone=9876543211, email='hapi@test.com', status='active')

        bb_user = User.objects.create_user(username='bb_api', password='Password@123', email='bbapi@test.com')
        bb_user.groups.add(self.bb_group)
        u_bb = user_table.objects.create(LOGIN=bb_user, name='API Blood Bank', email='bbapi@test.com', phone=9876543212, role='bloodbank', status='active', created_at=datetime.date.today())
        self.bb = blood_banks_table.objects.create(LOGIN=bb_user, blood_bank_name='API Blood Bank', license_number='BBLICAPI1', address='Kozhikode, Kerala', contact_person='Manager API', phone=9876543212, email='bbapi@test.com', status='active')

    def test_api_nearby_facilities_success(self):
        response = self.client.get('/myapp/api/nearby-facilities/?location=Kozhikode&blood_group=A+')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['location'], 'Kozhikode')
        self.assertIn('hospitals', data)
        self.assertIn('blood_banks', data)
        self.assertIn('donors', data)
        self.assertGreaterEqual(len(data['hospitals']), 1)
        self.assertEqual(data['hospitals'][0]['name'], 'API Hospital')
        self.assertIn('distance_str', data['hospitals'][0])


class ProximityBloodRequestIntegrationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.patient_group, _ = Group.objects.get_or_create(name='patient')
        self.hospital_group, _ = Group.objects.get_or_create(name='hospital')
        self.donor_group, _ = Group.objects.get_or_create(name='donor')

        # Hospital in Kozhikode
        h_user1 = User.objects.create_user(username='hosp_cal', password='Password@123', email='hospcal@test.com')
        h_user1.groups.add(self.hospital_group)
        u_h1 = user_table.objects.create(LOGIN=h_user1, name='Calicut Hospital', email='hospcal@test.com', phone=9876543211, role='hospital', status='active', created_at=datetime.date.today())
        self.hosp_cal = hospitl_table.objects.create(LOGIN=h_user1, USER=u_h1, hospital_name='Calicut Hospital', license_number='LICCAL1', address='Kozhikode, Kerala', contact_person='Dr. Cal', phone=9876543211, email='hospcal@test.com', status='active')

        # Hospital in Trivandrum
        h_user2 = User.objects.create_user(username='hosp_tvm', password='Password@123', email='hosptvm@test.com')
        h_user2.groups.add(self.hospital_group)
        u_h2 = user_table.objects.create(LOGIN=h_user2, name='Trivandrum Hospital', email='hosptvm@test.com', phone=9876543212, role='hospital', status='active', created_at=datetime.date.today())
        self.hosp_tvm = hospitl_table.objects.create(LOGIN=h_user2, USER=u_h2, hospital_name='Trivandrum Hospital', license_number='LICTVM1', address='Thiruvananthapuram, Kerala', contact_person='Dr. TVM', phone=9876543212, email='hosptvm@test.com', status='active')

        # Patient in Kozhikode
        self.pat_user = User.objects.create_user(username='patient_cal', password='Password@123', email='patcal@test.com')
        self.pat_user.groups.add(self.patient_group)
        u_pat = user_table.objects.create(LOGIN=self.pat_user, name='Patient Calicut', email='patcal@test.com', phone=9876543213, role='patient', status='active', created_at=datetime.date.today())
        self.patient_rec = patient_table.objects.create(LOGIN=self.pat_user, USER=u_pat, HOSPITAL=self.hosp_cal, name='Patient Calicut', blood_group='B+', address='Kozhikode, Kerala', is_first_login=False)

        # Donor in Kozhikode
        self.donor_user = User.objects.create_user(username='donor_cal', password='Password@123', email='donorcal@test.com')
        self.donor_user.groups.add(self.donor_group)
        u_don = user_table.objects.create(LOGIN=self.donor_user, name='Donor Calicut', email='donorcal@test.com', phone=9876543214, role='donor', status='active', created_at=datetime.date.today())
        self.donor_rec = donor_table.objects.create(LOGIN=self.donor_user, USER=u_don, blood_group='B+', dob=datetime.date(1998, 1, 1), address='Kozhikode, Kerala', last_donation_date='2026-01-01', eligibility_status='eligible')

    def test_patient_blood_request_page_does_not_show_distance(self):
        self.client.force_login(self.pat_user)
        response = self.client.get('/myapp/patient_blood_request/')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('nearest_hospitals', response.context)
        self.assertNotIn('nearest_bloodbanks', response.context)
        self.assertNotContains(response, 'Sorted by Proximity')
        self.assertNotContains(response, 'Nearby Healthcare & Blood Facilities')
        self.assertNotContains(response, 'km away')

    def test_patient_blood_request_submission(self):
        self.client.force_login(self.pat_user)
        future_date = (datetime.date.today() + datetime.timedelta(days=2)).strftime('%Y-%m-%d')
        response = self.client.post('/myapp/patient_blood_request/', {
            'patient_name': 'Emergency Patient',
            'age': '30',
            'blood_group': 'B+',
            'units_required': '2 Units',
            'required_date': future_date,
            'hospital': str(self.hosp_cal.id),
            'location': 'Kozhikode, Kerala',
            'description': 'Urgent requirement in Kozhikode'
        })
        self.assertRedirects(response, '/myapp/patient_home/')
        # Verify created request was associated with selected hospital
        req = blood_requests_table.objects.filter(patient_name='Emergency Patient').first()
        self.assertIsNotNone(req)
        self.assertEqual(req.HOSPITAL.id, self.hosp_cal.id)

    def test_donor_home_ranks_requests_by_proximity(self):
        # Create request 1 in Trivandrum (far)
        req_far = blood_requests_table.objects.create(
            PATIENT=self.patient_rec,
            HOSPITAL=self.hosp_tvm,
            patient_name='Far Patient',
            blood_group='B+',
            units_required='1',
            emergency='no',
            description='Far request in Trivandrum',
            location='Thiruvananthapuram, Kerala',
            request_status='APPROVED',
            created_at='2026-09-10 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=3)
        )
        # Create request 2 in Kozhikode (near)
        req_near = blood_requests_table.objects.create(
            PATIENT=self.patient_rec,
            HOSPITAL=self.hosp_cal,
            patient_name='Near Patient',
            blood_group='B+',
            units_required='1',
            emergency='yes',
            description='Near request in Kozhikode',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-09-10 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )

        self.client.force_login(self.donor_user)
        response = self.client.get('/myapp/donor_home/')
        self.assertEqual(response.status_code, 200)
        requests_list = list(response.context['verified_requests'])
        # The nearest request (Kozhikode) must be ranked before the far one (Trivandrum)
        self.assertGreaterEqual(len(requests_list), 2)
        self.assertEqual(requests_list[0].id, req_near.id)
        self.assertEqual(requests_list[1].id, req_far.id)
        self.assertNotContains(response, 'Nearest First')
        self.assertNotContains(response, 'Proximity Distance')

    def test_patient_home_blood_requests_feed_does_not_show_distance(self):
        # Create other patient and request in Kozhikode
        other_user = User.objects.create_user(username='other_pat', password='Password@123', email='otherpat@test.com')
        other_user.groups.add(self.patient_group)
        u_other = user_table.objects.create(LOGIN=other_user, name='Other Patient', email='otherpat@test.com', phone=9876543299, role='patient', status='active', created_at=datetime.date.today())
        other_patient_rec = patient_table.objects.create(LOGIN=other_user, USER=u_other, HOSPITAL=self.hosp_cal, name='Other Patient', blood_group='B+', address='Kozhikode, Kerala', is_first_login=False)

        req = blood_requests_table.objects.create(
            PATIENT=other_patient_rec,
            HOSPITAL=self.hosp_cal,
            patient_name='Other Patient',
            blood_group='B+',
            units_required='1',
            emergency='no',
            description='Test request',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-09-10 10:00:00',
            required_date=datetime.date.today() + datetime.timedelta(days=2)
        )
        self.client.force_login(self.pat_user)
        response = self.client.get('/myapp/patient_home/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Nearest First')
        self.assertNotContains(response, 'Proximity Distance')

    def test_question_mark_icon_removed_from_navbars(self):
        # Test patient home navbar
        self.client.force_login(self.pat_user)
        res_pat = self.client.get('/myapp/patient_home/')
        self.assertEqual(res_pat.status_code, 200)
        self.assertNotContains(res_pat, 'bi-question-circle')

        # Test patient blood request navbar
        res_req = self.client.get('/myapp/patient_blood_request/')
        self.assertEqual(res_req.status_code, 200)
        self.assertNotContains(res_req, 'bi-question-circle')

        # Test donor home navbar
        self.client.force_login(self.donor_user)
        res_don = self.client.get('/myapp/donor_home/')
        self.assertEqual(res_don.status_code, 200)
        self.assertNotContains(res_don, 'bi-question-circle')


class TransactionRecordsDonorNotificationTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Create Hospital User
        self.h_user = User.objects.create_user(username='hosp_tx_user', password='Password@123', email='hosp_tx@test.com')
        g_hosp, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(g_hosp)
        self.u_hosp = user_table.objects.create(
            LOGIN=self.h_user, name='City Transfusion Hospital', email='hosp_tx@test.com',
            phone=9876543210, role='hospital', status='approved', created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user, USER=self.u_hosp, hospital_name='City Transfusion Hospital',
            license_number='LIC-TX-001', address='Kozhikode, Kerala', contact_person='Dr. Tx',
            phone=9876543210, email='hosp_tx@test.com', status='active'
        )

        # Create Patient User & Profile
        self.p_user = User.objects.create_user(username='pat_tx_user', password='Password@123', email='pat_tx@test.com')
        g_pat, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(g_pat)
        self.u_pat = user_table.objects.create(
            LOGIN=self.p_user, name='Patient Tx', email='pat_tx@test.com',
            phone=9876543211, role='patient', status='approved', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user, USER=self.u_pat, HOSPITAL=self.hospital,
            name='Patient Tx', blood_group='O+', address='Kozhikode, Kerala'
        )

        # Create Donor 1
        self.d1_user = User.objects.create_user(username='donor1_tx', password='Password@123', email='d1_tx@test.com')
        g_don, _ = Group.objects.get_or_create(name='donor')
        self.d1_user.groups.add(g_don)
        self.u_d1 = user_table.objects.create(
            LOGIN=self.d1_user, name='Donor One', email='d1_tx@test.com',
            phone=9876543212, role='donor', status='approved', created_at=datetime.date.today()
        )
        self.donor1 = donor_table.objects.create(
            LOGIN=self.d1_user, USER=self.u_d1, dob=datetime.date(1995, 5, 10),
            blood_group='O+', address='Kozhikode, Kerala', eligibility_status='eligible'
        )

        # Create Donor 2
        self.d2_user = User.objects.create_user(username='donor2_tx', password='Password@123', email='d2_tx@test.com')
        self.d2_user.groups.add(g_don)
        self.u_d2 = user_table.objects.create(
            LOGIN=self.d2_user, name='Donor Two', email='d2_tx@test.com',
            phone=9876543213, role='donor', status='approved', created_at=datetime.date.today()
        )
        self.donor2 = donor_table.objects.create(
            LOGIN=self.d2_user, USER=self.u_d2, dob=datetime.date(1996, 6, 12),
            blood_group='O+', address='Kozhikode, Kerala', eligibility_status='eligible'
        )

        # Create Blood Request
        self.blood_req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='2 Units',
            location='Kozhikode, Kerala',
            description='Surgery blood required',
            request_status='APPROVED',
            emergency='yes',
            created_at='2026-09-30',
            verified_at='2026-09-30'
        )

    def test_transfusion_records_notify_all_respective_donors_and_increment_donation(self):
        # Initial check: neither donor has donations
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor1).count(), 0)
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor2).count(), 0)

        # Both donors accept the blood request (like members joining a WhatsApp group)
        donor_response_table.objects.create(BLOOD_REQUEST=self.blood_req, DONOR=self.donor1, response_status='ACCEPTED')
        donor_response_table.objects.create(BLOOD_REQUEST=self.blood_req, DONOR=self.donor2, response_status='ACCEPTED')

        # Hospital records transfusion transaction and fulfills request
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.blood_req.id,
            'donor_id': [str(self.donor1.id), str(self.donor2.id)],
            'blood_bag_id': ['BAG-001', 'BAG-002'],
            'quantity': ['1 Unit', '1 Unit'],
            'staff_name': 'Nurse Alice',
            'clinical_notes': 'Transfusion completed successfully',
            'action_type': 'fulfill'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # 1. Verify donation history is created for BOTH donors (incrementing total donations)
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor1).count(), 1)
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor2).count(), 1)

        # 2. Verify donor response status is updated to DONATED for both
        r1 = donor_response_table.objects.get(BLOOD_REQUEST=self.blood_req, DONOR=self.donor1)
        r2 = donor_response_table.objects.get(BLOOD_REQUEST=self.blood_req, DONOR=self.donor2)
        self.assertEqual(r1.response_status, 'DONATED')
        self.assertEqual(r2.response_status, 'DONATED')

        # 3. Verify donor eligibility is updated to ineligible and last donation is today
        self.donor1.refresh_from_db()
        self.donor2.refresh_from_db()
        self.assertEqual(self.donor1.last_donation_date, datetime.date.today())
        self.assertEqual(self.donor1.eligibility_status, 'ineligible')
        self.assertEqual(self.donor2.last_donation_date, datetime.date.today())
        self.assertEqual(self.donor2.eligibility_status, 'ineligible')

        # 4. Donor 1 logs in -> views dashboard: total donations incremented and notification received
        self.client.force_login(self.d1_user)
        d1_res = self.client.get('/myapp/donor_home/')
        self.assertEqual(d1_res.status_code, 200)
        self.assertEqual(len(d1_res.context['donations']), 1)
        # Notification contains donation message
        notif_messages = [n['message'] for n in d1_res.context['notifications']]
        self.assertTrue(any('Thank you for your generous donation' in m for m in notif_messages))

        # 5. Donor 2 logs in -> views dashboard: total donations incremented and notification received
        self.client.force_login(self.d2_user)
        d2_res = self.client.get('/myapp/donor_home/')
        self.assertEqual(d2_res.status_code, 200)
        self.assertEqual(len(d2_res.context['donations']), 1)
        notif_messages_2 = [n['message'] for n in d2_res.context['notifications']]
        self.assertTrue(any('Thank you for your generous donation' in m for m in notif_messages_2))

    def test_complete_blood_request_notifies_and_increments_for_accepted_donors(self):
        # Donor 1 accepts the request
        donor_response_table.objects.create(BLOOD_REQUEST=self.blood_req, DONOR=self.donor1, response_status='ACCEPTED')

        # Hospital completes request via complete_blood_request
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/complete_blood_request/', {'request_id': self.blood_req.id})
        self.assertRedirects(response, '/myapp/hospital_dashboard/')

        # Verify donor 1 received donation record and increment
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor1).count(), 1)
        r1 = donor_response_table.objects.get(BLOOD_REQUEST=self.blood_req, DONOR=self.donor1)
        self.assertEqual(r1.response_status, 'DONATED')

    def test_transfusion_draft_then_fulfill_does_not_duplicate_donations(self):
        # Donor accepts request
        donor_response_table.objects.create(BLOOD_REQUEST=self.blood_req, DONOR=self.donor1, response_status='ACCEPTED')

        self.client.force_login(self.h_user)
        # Step 1: Save draft
        res1 = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.blood_req.id,
            'donor_id': [f"DONOR{self.donor1.id:03d}"],
            'blood_bag_id': ['BAG-DRAFT-1'],
            'quantity': ['1 Unit'],
            'staff_name': 'Nurse Bob',
            'clinical_notes': 'Draft initial recording',
            'action_type': 'save'
        })
        self.assertRedirects(res1, '/myapp/hospital_dashboard/')
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor1).count(), 1)

        # Step 2: Fulfill request
        res2 = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.blood_req.id,
            'donor_id': [f"DONOR{self.donor1.id:03d}"],
            'blood_bag_id': ['BAG-FINAL-1'],
            'quantity': ['1 Unit'],
            'staff_name': 'Nurse Bob',
            'clinical_notes': 'Transfusion fulfilled',
            'action_type': 'fulfill'
        })
        self.assertRedirects(res2, '/myapp/hospital_dashboard/')
        # Should still be exactly 1 donation record (no duplicates)
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor1).count(), 1)

    def test_bloodbank_add_donation_updates_eligibility_and_increments(self):
        # Create blood bank user
        bb_user = User.objects.create_user(username='bb_tx_user', password='Password@123', email='bb_tx@test.com')
        g_bb, _ = Group.objects.get_or_create(name='bloodbank')
        bb_user.groups.add(g_bb)
        bb = blood_banks_table.objects.create(
            LOGIN=bb_user, blood_bank_name='Regional Blood Bank', license_number='LIC-BB-99',
            address='Kozhikode, Kerala', contact_person='Mr. Bank', phone=9876543214,
            email='bb_tx@test.com', status='active'
        )
        blood_inventory_table.objects.create(BLOOD_BANK=bb, blood_group='O+', units_available='5', last_updated='2026-09-30')

        self.client.force_login(bb_user)
        response = self.client.post('/myapp/bloodbank_home/', {
            'action': 'add_donation',
            'donor_id': str(self.donor1.id),
            'blood_group': 'O+',
            'units_donated': '1'
        })
        self.assertRedirects(response, '/myapp/bloodbank_home/')

        # Verify donation record created
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor1).count(), 1)
        self.donor1.refresh_from_db()
        self.assertEqual(self.donor1.last_donation_date, datetime.date.today())
        self.assertEqual(self.donor1.eligibility_status, 'ineligible')


class AppointmentRestrictionsAndPatientPortalTests(TestCase):
    def setUp(self):
        self.patient_group, _ = Group.objects.get_or_create(name='patient')
        self.donor_group, _ = Group.objects.get_or_create(name='donor')
        self.bloodbank_group, _ = Group.objects.get_or_create(name='bloodbank')
        self.hospital_group, _ = Group.objects.get_or_create(name='hospital')

        # Hospital setup
        self.hosp_user = User.objects.create_user(username='hosp_appt', password='Password@123', email='hosp_appt@test.com')
        self.hosp_user.groups.add(self.hospital_group)
        self.u_hosp = user_table.objects.create(
            LOGIN=self.hosp_user, name='Appt Hospital', email='hosp_appt@test.com',
            phone=9876543210, role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hosp = hospitl_table.objects.create(
            LOGIN=self.hosp_user, USER=self.u_hosp, hospital_name='Appt Hospital',
            license_number='LIC-APPT-1', address='Kozhikode, Kerala',
            contact_person='Dr. Appt', phone=9876543210, email='hosp_appt@test.com', status='approved'
        )

        # Blood Bank setup
        self.bb_user = User.objects.create_user(username='bb_appt', password='Password@123', email='bb_appt@test.com')
        self.bb_user.groups.add(self.bloodbank_group)
        self.bb = blood_banks_table.objects.create(
            LOGIN=self.bb_user, blood_bank_name='Appt City Blood Bank',
            license_number='LIC-BB-APPT', address='Kozhikode, Kerala',
            contact_person='Mr. Appt Bank', phone=9876543211, email='bb_appt@test.com', status='approved'
        )

        # Patient user setup
        self.pat_user = User.objects.create_user(username='pat_appt_user', password='Password@123', email='pat_appt@test.com')
        self.pat_user.groups.add(self.patient_group)
        self.u_pat = user_table.objects.create(
            LOGIN=self.pat_user, name='Patient Appt', email='pat_appt@test.com',
            phone=9876543212, role='patient', status='active', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.pat_user, USER=self.u_pat, HOSPITAL=self.hosp,
            name='Patient Appt', blood_group='O+', address='Kozhikode, Kerala', is_first_login=False
        )

        # Donor user setup
        self.donor_user = User.objects.create_user(username='donor_appt_user', password='Password@123', email='donor_appt@test.com')
        self.donor_user.groups.add(self.donor_group)
        self.u_donor = user_table.objects.create(
            LOGIN=self.donor_user, name='Donor Appt', email='donor_appt@test.com',
            phone=9876543213, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.donor_user, USER=self.u_donor, dob=datetime.date(1995, 5, 20),
            blood_group='O+', address='Kozhikode, Kerala', eligibility_status='eligible'
        )

    def test_patient_home_appointments_tab_and_context(self):
        self.client.force_login(self.pat_user)
        response = self.client.get('/myapp/patient_home/?tab=appointments')
        self.assertEqual(response.status_code, 200)
        self.assertIn('my_appointments', response.context)
        self.assertIn('all_bloodbanks', response.context)
        self.assertTrue(response.context['can_apply_appointment'])
        self.assertEqual(response.context['appointment_blocked_reason'], '')
        self.assertContains(response, 'tab-panel-appointments')
        self.assertContains(response, 'tab-btn-appointments')
        self.assertContains(response, 'id="appointmentForm"')
        self.assertContains(response, 'appointmentAlertModal')

    def test_patient_can_request_and_cancel_appointment(self):
        self.client.force_login(self.pat_user)
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        response = self.client.post('/myapp/request_appointment/', {
            'blood_bank_id': self.bb.id,
            'appointment_date': tomorrow,
            'time_slot': '10:00 AM - 11:00 AM',
            'notes': 'Patient voluntary donation request',
            'is_ajax': '1'
        }, HTTP_REFERER='http://testserver/myapp/patient_home/?tab=appointments')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'success')
        self.assertIn('appointment_id', data)

        appt = appointment_table.objects.get(id=data['appointment_id'])
        self.assertEqual(appt.USER, self.u_pat)
        self.assertEqual(appt.status, 'PENDING')

        # Cancel appointment
        cancel_resp = self.client.get(
            f'/myapp/cancel_appointment/{appt.id}/',
            HTTP_REFERER='http://testserver/myapp/patient_home/?tab=appointments'
        )
        self.assertRedirects(cancel_resp, '/myapp/patient_home/?tab=appointments')
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'CANCELLED')

    def test_user_with_active_blood_request_cannot_apply_for_appointment(self):
        # Create an active blood request for patient
        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            patient_name='Patient Appt',
            blood_group='O+',
            units_required='2',
            emergency='yes',
            description='Active request test',
            location='Kozhikode, Kerala',
            request_status='PENDING',
            created_at='2026-09-30',
            required_date=datetime.date.today() + datetime.timedelta(days=1)
        )

        self.client.force_login(self.pat_user)
        home_resp = self.client.get('/myapp/patient_home/')
        self.assertEqual(home_resp.status_code, 200)
        self.assertTrue(home_resp.context['has_active_request'])
        self.assertFalse(home_resp.context['can_apply_appointment'])
        self.assertIn('active blood request', home_resp.context['appointment_blocked_reason'])

        # Attempt to apply for appointment via AJAX
        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        post_resp = self.client.post('/myapp/request_appointment/', {
            'blood_bank_id': self.bb.id,
            'appointment_date': tomorrow,
            'time_slot': '09:00 AM - 10:00 AM',
            'is_ajax': '1'
        }, HTTP_REFERER='http://testserver/myapp/patient_home/?tab=appointments')

        self.assertEqual(post_resp.status_code, 400)
        self.assertEqual(post_resp.json()['status'], 'error')
        self.assertIn('active blood request', post_resp.json()['message'])
        self.assertEqual(appointment_table.objects.filter(USER=self.u_pat).count(), 0)

        # Also test donor who has an active blood request
        pat_for_donor = patient_table.objects.create(
            LOGIN=self.donor_user, USER=self.u_donor, HOSPITAL=self.hosp,
            name='Donor Self', blood_group='O+', address='Kozhikode, Kerala', is_first_login=False
        )
        blood_requests_table.objects.create(
            PATIENT=pat_for_donor,
            HOSPITAL=self.hosp,
            blood_group='O+',
            units_required='1',
            emergency='no',
            description='Donor request',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-09-30'
        )

        self.client.force_login(self.donor_user)
        donor_resp = self.client.get('/myapp/donor_home/')
        self.assertTrue(donor_resp.context['has_active_request'])
        self.assertFalse(donor_resp.context['can_apply_appointment'])

        donor_post_resp = self.client.post('/myapp/request_appointment/', {
            'blood_bank_id': self.bb.id,
            'appointment_date': tomorrow,
            'time_slot': '09:00 AM - 10:00 AM',
            'is_ajax': '1'
        }, HTTP_REFERER='http://testserver/myapp/donor_home/?tab=appointments')
        self.assertEqual(donor_post_resp.status_code, 400)
        self.assertIn('active blood request', donor_post_resp.json()['message'])

    def test_inactive_blood_request_does_not_block_appointment(self):
        # Create completed and rejected requests
        blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            patient_name='Patient Appt',
            blood_group='O+',
            units_required='1',
            emergency='no',
            description='Old completed request',
            location='Kozhikode, Kerala',
            request_status='COMPLETED',
            created_at=(datetime.date.today() - datetime.timedelta(days=95)).strftime('%Y-%m-%d'),
            required_date=datetime.date.today() - datetime.timedelta(days=95)
        )
        blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            patient_name='Patient Appt',
            blood_group='O+',
            units_required='1',
            emergency='no',
            description='Old rejected request',
            location='Kozhikode, Kerala',
            request_status='REJECTED',
            created_at='2026-09-02'
        )

        self.client.force_login(self.pat_user)
        home_resp = self.client.get('/myapp/patient_home/')
        self.assertFalse(home_resp.context['has_active_request'])
        self.assertTrue(home_resp.context['can_apply_appointment'])

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        post_resp = self.client.post('/myapp/request_appointment/', {
            'blood_bank_id': self.bb.id,
            'appointment_date': tomorrow,
            'time_slot': '11:00 AM - 12:00 PM',
            'is_ajax': '1'
        }, HTTP_REFERER='http://testserver/myapp/patient_home/?tab=appointments')
        self.assertEqual(post_resp.status_code, 200)
        self.assertEqual(post_resp.json()['status'], 'success')

    def test_ineligible_person_cannot_apply_for_appointment(self):
        # Mark donor as ineligible
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        self.client.force_login(self.donor_user)
        donor_resp = self.client.get('/myapp/donor_home/')
        self.assertFalse(donor_resp.context['is_eligible'])
        self.assertFalse(donor_resp.context['can_apply_appointment'])

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        post_resp = self.client.post('/myapp/request_appointment/', {
            'blood_bank_id': self.bb.id,
            'appointment_date': tomorrow,
            'time_slot': '01:00 PM - 02:00 PM',
            'is_ajax': '1'
        }, HTTP_REFERER='http://testserver/myapp/donor_home/?tab=appointments')

        self.assertEqual(post_resp.status_code, 400)
        self.assertIn('not eligible', post_resp.json()['message'].lower())

        # Test donor who donated within 90 days
        self.donor.eligibility_status = 'eligible'
        self.donor.last_donation_date = datetime.date.today() - datetime.timedelta(days=30)
        self.donor.save()

        donor_resp2 = self.client.get('/myapp/donor_home/')
        self.assertFalse(donor_resp2.context['is_eligible'])
        self.assertFalse(donor_resp2.context['can_apply_appointment'])

        post_resp2 = self.client.post('/myapp/request_appointment/', {
            'blood_bank_id': self.bb.id,
            'appointment_date': tomorrow,
            'time_slot': '01:00 PM - 02:00 PM',
            'is_ajax': '1'
        }, HTTP_REFERER='http://testserver/myapp/donor_home/?tab=appointments')

        self.assertEqual(post_resp2.status_code, 400)
        self.assertIn('90-day waiting period', post_resp2.json()['message'])

    def test_hospital_with_blood_bank_registration_creates_blood_bank_record(self):
        post_data = {
            'hospital_name': 'City General Hospital',
            'license_number': 'LIC-CGH-101',
            'address': 'Kozhikode, Kerala',
            'contact_person': 'Dr. Sharma',
            'phone': '9876543210',
            'email': 'citygeneral@example.com',
            'username': 'citygeneral_hosp',
            'password': 'Password@123',
            'confirm_password': 'Password@123',
            'has_blood_bank': 'yes'
        }
        res = self.client.post('/myapp/hospital_registration/', post_data)
        self.assertRedirects(res, '/myapp/loginpage/')

        hosp = hospitl_table.objects.filter(hospital_name='City General Hospital').first()
        self.assertIsNotNone(hosp)
        self.assertEqual(hosp.has_blood_bank, 'yes')

        bb = blood_banks_table.objects.filter(LOGIN=hosp.LOGIN).first()
        self.assertIsNotNone(bb)
        self.assertEqual(bb.blood_bank_name, 'City General Hospital Blood Bank')

        # Check inventory records for all 8 blood groups exist
        inv_count = blood_inventory_table.objects.filter(BLOOD_BANK=bb).count()
        self.assertEqual(inv_count, 8)

    def test_hospital_with_blood_bank_receives_and_confirms_appointment(self):
        # Setup hospital with blood bank
        h_user = User.objects.create_user(username='hosp_bb_appts', password='Password@123', email='hosp_bb_appts@example.com')
        grp, _ = Group.objects.get_or_create(name='hospital')
        h_user.groups.add(grp)
        h_u_tab = user_table.objects.create(
            LOGIN=h_user, name='Apollo Blood Bank Hospital', email='hosp_bb_appts@example.com',
            phone=9876543211, role='hospital', status='active', created_at=datetime.date.today()
        )
        hosp = hospitl_table.objects.create(
            LOGIN=h_user, USER=h_u_tab, hospital_name='Apollo Blood Bank Hospital',
            license_number='LIC-APOLLO-BB', address='Calicut, Kerala', contact_person='Dr. Apollo',
            phone=9876543211, email='hosp_bb_appts@example.com', status='active', has_blood_bank='yes'
        )

        from myapp.views import ensure_hospital_blood_bank
        bb = ensure_hospital_blood_bank(hosp)
        self.assertIsNotNone(bb)

        # Donor requests appointment at this hospital blood bank
        d_user = User.objects.create_user(username='donor_for_hosp', password='Password@123', email='donor_hosp@example.com')
        d_grp, _ = Group.objects.get_or_create(name='donor')
        d_user.groups.add(d_grp)
        d_u_tab = user_table.objects.create(
            LOGIN=d_user, name='Donor Rahul', email='donor_hosp@example.com',
            phone=9876543212, role='donor', status='active', created_at=datetime.date.today()
        )
        donor_obj = donor_table.objects.create(
            LOGIN=d_user, USER=d_u_tab, dob=datetime.date(1995, 1, 1),
            blood_group='B+', address='Calicut, Kerala', eligibility_status='eligible'
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=2)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=d_u_tab,
            BLOOD_BANK=bb,
            appointment_date=tomorrow,
            time_slot='10:00 AM - 11:00 AM',
            purpose='Voluntary Blood Donation',
            status='PENDING'
        )

        # Hospital logs in and views dashboard
        self.client.force_login(h_user)
        dash_res = self.client.get('/myapp/hospital_dashboard/?tab=appointments')
        self.assertEqual(dash_res.status_code, 200)

        # Hospital should see nav-appointments and tab-panel-appointments
        self.assertContains(dash_res, 'id="nav-appointments"')
        self.assertContains(dash_res, 'id="tab-panel-appointments"')
        self.assertContains(dash_res, 'Donor Rahul')
        self.assertContains(dash_res, 'B+')
        self.assertContains(dash_res, '10:00 AM - 11:00 AM')

        # Appointment notification should be present in context
        notif_titles = [n['title'] for n in dash_res.context['notifications']]
        self.assertTrue(any('New Appointment Request' in t for t in notif_titles))

        # Hospital confirms appointment
        confirm_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'approve_appointment',
            'appointment_id': appt.id
        })
        self.assertRedirects(confirm_res, '/myapp/hospital_dashboard/?tab=appointments')

        appt.refresh_from_db()
        self.assertEqual(appt.status, 'APPROVED')

        # After confirmation, dashboard should display confirmed appointment in appointments tab with units_donated measurement box
        dash_after = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(dash_after.status_code, 200)
        self.assertIn('confirmed_appointments', dash_after.context)
        self.assertEqual(len(dash_after.context['confirmed_appointments']), 1)
        self.assertNotContains(dash_after, 'Expected Inventory Inflow from Confirmed Appointments')
        self.assertContains(dash_after, 'name="units_donated"')
        self.assertContains(dash_after, 'max="750"')
        self.assertContains(dash_after, '>ml</span>')
        self.assertContains(dash_after, 'id="hospital-appt-badge"')
        self.assertContains(dash_after, 'clearHospitalNotificationBadges')

        # Notification for confirmed appointment should be emitted
        notifs_after = [n['title'] for n in dash_after.context['notifications']]
        self.assertTrue(any('Appointment Confirmed (Inventory Expected Inflow)' in t for t in notifs_after))

    def test_hospital_blood_bank_rejects_appointment(self):
        h_user = User.objects.create_user(username='hosp_reject_bb', password='Password@123', email='hosp_rej@example.com')
        grp, _ = Group.objects.get_or_create(name='hospital')
        h_user.groups.add(grp)
        h_u_tab = user_table.objects.create(
            LOGIN=h_user, name='Rejection Test Hospital', email='hosp_rej@example.com',
            phone=9876543213, role='hospital', status='active', created_at=datetime.date.today()
        )
        hosp = hospitl_table.objects.create(
            LOGIN=h_user, USER=h_u_tab, hospital_name='Rejection Test Hospital',
            license_number='LIC-REJ-HOSP', address='Kozhikode', contact_person='Dr. Rej',
            phone=9876543213, email='hosp_rej@example.com', status='active', has_blood_bank='yes'
        )

        from myapp.views import ensure_hospital_blood_bank
        bb = ensure_hospital_blood_bank(hosp)

        d_user = User.objects.create_user(username='donor_to_reject', password='Password@123', email='d_rej@example.com')
        d_u_tab = user_table.objects.create(
            LOGIN=d_user, name='Donor Meera', email='d_rej@example.com',
            phone=9876543214, role='donor', status='active', created_at=datetime.date.today()
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=3)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=d_u_tab, BLOOD_BANK=bb, appointment_date=tomorrow,
            time_slot='02:00 PM - 03:00 PM', purpose='Platelet Donation', status='PENDING'
        )

        self.client.force_login(h_user)
        rej_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'reject_appointment',
            'appointment_id': appt.id
        })
        self.assertRedirects(rej_res, '/myapp/hospital_dashboard/?tab=appointments')

        appt.refresh_from_db()
        self.assertEqual(appt.status, 'REJECTED')

    def test_independent_blood_bank_confirms_appointment_and_displays_inflow_notice(self):
        bb_user = User.objects.create_user(username='indep_bb_user', password='Password@123', email='indep_bb@example.com')
        bb_grp, _ = Group.objects.get_or_create(name='blood_bank')
        bb_user.groups.add(bb_grp)
        bb = blood_banks_table.objects.create(
            LOGIN=bb_user, blood_bank_name='Independent City Blood Bank',
            license_number='LIC-INDEP-001', address='Calicut', contact_person='Staff John',
            phone=9876543215, email='indep_bb@example.com', status='active'
        )

        d_user = User.objects.create_user(username='donor_for_indep', password='Password@123', email='d_indep@example.com')
        d_u_tab = user_table.objects.create(
            LOGIN=d_user, name='Donor Sneha', email='d_indep@example.com',
            phone=9876543216, role='donor', status='active', created_at=datetime.date.today()
        )
        donor_table.objects.create(
            LOGIN=d_user, USER=d_u_tab, dob=datetime.date(1996, 2, 2),
            blood_group='O+', address='Calicut', eligibility_status='eligible'
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=d_u_tab, BLOOD_BANK=bb, appointment_date=tomorrow,
            time_slot='11:00 AM - 12:00 PM', purpose='Voluntary Blood Donation', status='PENDING'
        )

        self.client.force_login(bb_user)
        # Pending appointment notification
        res_pending = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(res_pending.status_code, 200)
        self.assertTrue(any('New Appointment Request' in n['title'] for n in res_pending.context['notifications']))

        # Confirm appointment
        post_res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'approve_appointment',
            'appointment_id': appt.id
        })
        self.assertRedirects(post_res, '/myapp/bloodbank_home/')

        appt.refresh_from_db()
        self.assertEqual(appt.status, 'APPROVED')

        # Check that inflow notice is removed from bloodbank_home dashboard and units_donated input is present
        res_after = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(res_after.status_code, 200)
        self.assertNotContains(res_after, 'Expected Inventory Inflow from Confirmed Appointments')
        self.assertContains(res_after, 'name="units_donated"')
        self.assertContains(res_after, 'max="750"')
        self.assertContains(res_after, '>ml</span>')
        self.assertContains(res_after, 'id="bb-sidebar-appt-count"')
        self.assertContains(res_after, 'clearBloodBankNotificationBadges')
        self.assertContains(res_after, 'Donor Sneha')

    def test_hospital_blood_bank_mark_appointment_donated_increments_inventory_and_donor_total(self):
        h_user = User.objects.create_user(username='hosp_donated_user', password='Password@123', email='hosp_don@example.com')
        grp, _ = Group.objects.get_or_create(name='hospital')
        h_user.groups.add(grp)
        h_u_tab = user_table.objects.create(
            LOGIN=h_user, name='Donation Hospital', email='hosp_don@example.com',
            phone=9876543220, role='hospital', status='active', created_at=datetime.date.today()
        )
        hosp = hospitl_table.objects.create(
            LOGIN=h_user, USER=h_u_tab, hospital_name='Donation Hospital',
            license_number='LIC-DON-HOSP', address='Kozhikode', contact_person='Dr. Don',
            phone=9876543220, email='hosp_don@example.com', status='active', has_blood_bank='yes'
        )

        from myapp.views import ensure_hospital_blood_bank
        bb = ensure_hospital_blood_bank(hosp)

        d_user = User.objects.create_user(username='donor_visit_user', password='Password@123', email='donor_visit@example.com')
        d_grp, _ = Group.objects.get_or_create(name='donor')
        d_user.groups.add(d_grp)
        d_u_tab = user_table.objects.create(
            LOGIN=d_user, name='Donor Arjun', email='donor_visit@example.com',
            phone=9876543221, role='donor', status='active', created_at=datetime.date.today()
        )
        donor_obj = donor_table.objects.create(
            LOGIN=d_user, USER=d_u_tab, dob=datetime.date(1998, 4, 15),
            blood_group='A+', address='Kozhikode', eligibility_status='eligible'
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=d_u_tab, BLOOD_BANK=bb, appointment_date=tomorrow,
            time_slot='09:00 AM - 10:00 AM', purpose='Voluntary Blood Donation', status='APPROVED'
        )

        inv_a = blood_inventory_table.objects.get(BLOOD_BANK=bb, blood_group='A+')
        self.assertEqual(inv_a.units_available, '0')
        self.assertEqual(donation_history_table.objects.filter(DONOR=donor_obj).count(), 0)

        # Attempting donation exceeding 750 ml fails validation
        self.client.force_login(h_user)
        invalid_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '800'
        }, follow=True)
        self.assertContains(invalid_res, 'A person can donate up to 750 ml only')
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'APPROVED')
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '0')

        # Hospital marks appointment as donated with valid volume (450 ml <= 750 ml)
        post_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '450'
        })
        self.assertRedirects(post_res, '/myapp/hospital_dashboard/?tab=appointments')

        appt.refresh_from_db()
        self.assertEqual(appt.status, 'COMPLETED')

        # Check inventory incremented by 450 ml (= 1.29 units)
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '1.29')

        # Check donation history recorded
        donor_donations = donation_history_table.objects.filter(DONOR=donor_obj)
        self.assertEqual(donor_donations.count(), 1)
        self.assertEqual(donor_donations.first().blood_group, 'A+')
        self.assertEqual(donor_donations.first().units_donated, '450')

        # Check donor status updated
        donor_obj.refresh_from_db()
        self.assertEqual(donor_obj.last_donation_date, datetime.date.today())
        self.assertEqual(donor_obj.eligibility_status, 'ineligible')

        # Donor logs in and checks donor_home
        self.client.force_login(d_user)
        donor_resp = self.client.get('/myapp/donor_home/')
        self.assertEqual(donor_resp.status_code, 200)
        self.assertEqual(len(donor_resp.context['donations']), 1)
        self.assertContains(donor_resp, 'Donated')
        self.assertTrue(any('Donation Recorded' in n['title'] for n in donor_resp.context['notifications']))

    def test_independent_blood_bank_mark_appointment_donated_increments_inventory_and_donor_total(self):
        bb_user = User.objects.create_user(username='indep_don_bb', password='Password@123', email='indep_don@example.com')
        bb_grp, _ = Group.objects.get_or_create(name='blood_bank')
        bb_user.groups.add(bb_grp)
        bb = blood_banks_table.objects.create(
            LOGIN=bb_user, blood_bank_name='Metro Blood Bank',
            license_number='LIC-METRO-01', address='Kozhikode', contact_person='Staff Roy',
            phone=9876543222, email='indep_don@example.com', status='active'
        )
        inv_o = blood_inventory_table.objects.create(
            BLOOD_BANK=bb, blood_group='O-', units_available='2', last_updated=datetime.date.today().strftime('%Y-%m-%d %H:%M:%S')
        )

        d_user = User.objects.create_user(username='donor_metro_user', password='Password@123', email='donor_metro@example.com')
        d_grp, _ = Group.objects.get_or_create(name='donor')
        d_user.groups.add(d_grp)
        d_u_tab = user_table.objects.create(
            LOGIN=d_user, name='Donor Anjali', email='donor_metro@example.com',
            phone=9876543223, role='donor', status='active', created_at=datetime.date.today()
        )
        donor_obj = donor_table.objects.create(
            LOGIN=d_user, USER=d_u_tab, dob=datetime.date(1997, 6, 10),
            blood_group='O-', address='Kozhikode', eligibility_status='eligible'
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=d_u_tab, BLOOD_BANK=bb, appointment_date=tomorrow,
            time_slot='03:00 PM - 04:00 PM', purpose='Voluntary Blood Donation', status='APPROVED'
        )

        # Attempt exceeding 750 ml
        self.client.force_login(bb_user)
        invalid_res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '900'
        }, follow=True)
        self.assertContains(invalid_res, 'A person can donate up to 750 ml only')
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'APPROVED')
        inv_o.refresh_from_db()
        self.assertEqual(inv_o.units_available, '2')

        # Valid donation of 350 ml
        post_res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '350'
        })
        self.assertRedirects(post_res, '/myapp/bloodbank_home/?tab=appointments')

        appt.refresh_from_db()
        self.assertEqual(appt.status, 'COMPLETED')

        # Check inventory incremented from 2 by 350 ml (= 1 unit) to 3 units
        inv_o.refresh_from_db()
        self.assertEqual(inv_o.units_available, '3')

        # Check donor donation history
        donor_hist = donation_history_table.objects.filter(DONOR=donor_obj)
        self.assertEqual(donor_hist.count(), 1)
        self.assertEqual(donor_hist.first().units_donated, '350')


class PasswordCopyPasteDisabledTests(TestCase):
    def setUp(self):
        self.client = Client()

    def test_patient_registration_password_copy_paste_disabled(self):
        response = self.client.get('/myapp/patient_registration/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('oncopy="return false;"', content)
        self.assertIn('onpaste="return false;"', content)
        self.assertIn('oncut="return false;"', content)
        self.assertIn('Pasting is disabled for password fields', content)

    def test_donor_registration_password_copy_paste_disabled(self):
        response = self.client.get('/myapp/donor_registration/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('oncopy="return false;"', content)
        self.assertIn('onpaste="return false;"', content)
        self.assertIn('oncut="return false;"', content)
        self.assertIn('Pasting is disabled for password fields', content)

    def test_hospital_registration_password_copy_paste_disabled(self):
        response = self.client.get('/myapp/hospital_registration/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('oncopy="return false;"', content)
        self.assertIn('onpaste="return false;"', content)
        self.assertIn('oncut="return false;"', content)
        self.assertIn('Pasting is disabled for password fields', content)

    def test_bloodbank_registration_password_copy_paste_disabled(self):
        response = self.client.get('/myapp/bloodbank_registration/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('oncopy="return false;"', content)
        self.assertIn('onpaste="return false;"', content)
        self.assertIn('oncut="return false;"', content)
        self.assertIn('Pasting is disabled for password fields', content)

    def test_reset_password_copy_paste_disabled(self):
        user = User.objects.create_user(username='testresetuser', password='password123', email='test@example.com')
        session = self.client.session
        session['reset_user_id'] = user.id
        session.save()
        response = self.client.get('/myapp/reset_password/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('oncopy="return false;"', content)
        self.assertIn('onpaste="return false;"', content)
        self.assertIn('oncut="return false;"', content)
        self.assertIn('Pasting is disabled for password fields', content)

    def test_login_password_copy_paste_disabled(self):
        response = self.client.get('/myapp/loginpage/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')
        self.assertIn('oncopy="return false;"', content)
        self.assertIn('onpaste="return false;"', content)
        self.assertIn('oncut="return false;"', content)
        self.assertIn('Pasting is disabled for password fields', content)


class EditProfileLastDonationLockTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='lock_donor_user', password='Password@123', email='lock_donor@gmail.com')
        group_d, _ = Group.objects.get_or_create(name='donor')
        self.user.groups.add(group_d)

        self.utab = user_table.objects.create(
            LOGIN=self.user,
            name='Lock Donor',
            email='lock_donor@gmail.com',
            phone=9876543210,
            role='donor',
            status='active',
            created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.user,
            USER=self.utab,
            dob=datetime.date(1995, 5, 20),
            blood_group='O+',
            address='Kozhikode, Kerala',
            eligibility_status='eligible'
        )

    def test_last_donation_can_be_edited_when_no_system_donations(self):
        self.client.force_login(self.user)
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'Lock Donor Updated',
            'email': 'lock_donor@gmail.com',
            'phone': '9876543210',
            'blood_group': 'O+',
            'address': 'New Address',
            'last_donation': '2026-01-01'
        })
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.last_donation_date, datetime.date(2026, 1, 1))

    def test_last_donation_cannot_be_changed_after_system_donation_incremented(self):
        # Total donation is incremented using the process of donation in the application
        donation_date = datetime.date.today()
        donation_history_table.objects.create(
            DONOR=self.donor,
            donation_date=donation_date,
            blood_group='O+',
            units_donated='350',
            donation_type='Whole Blood'
        )
        self.donor.last_donation_date = donation_date
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        self.client.force_login(self.user)

        # Attempt to change last donation date in edit profile to bypass cooldown
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'Lock Donor Name Changed',
            'email': 'lock_donor@gmail.com',
            'phone': '9876543210',
            'blood_group': 'O+',
            'address': 'Updated Street Address',
            'last_donation': '2025-01-01'  # Attempting to change to old date
        })
        self.donor.refresh_from_db()
        self.utab.refresh_from_db()

        # Date must NOT be edited; must remain the system-recorded donation date
        self.assertEqual(self.donor.last_donation_date, donation_date)
        self.assertEqual(self.donor.eligibility_status, 'ineligible')
        # Other profile fields are successfully updated
        self.assertEqual(self.utab.name, 'Lock Donor Name Changed')
        self.assertEqual(self.donor.address, 'Updated Street Address')

    def test_last_donation_cannot_be_cleared_after_system_donation(self):
        # Total donation is incremented using donation process
        donation_date = datetime.date.today()
        donation_history_table.objects.create(
            DONOR=self.donor,
            donation_date=donation_date,
            blood_group='O+',
            units_donated='350',
            donation_type='Whole Blood'
        )
        self.donor.last_donation_date = donation_date
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        self.client.force_login(self.user)

        # Attempt to clear last donation date in edit profile
        response = self.client.post('/myapp/edit_profile/', {
            'full_name': 'Lock Donor',
            'email': 'lock_donor@gmail.com',
            'phone': '9876543210',
            'blood_group': 'O+',
            'address': 'Kozhikode, Kerala',
            'last_donation': ''
        })
        self.donor.refresh_from_db()

        # Date must NOT be cleared
        self.assertEqual(self.donor.last_donation_date, donation_date)
        self.assertEqual(self.donor.eligibility_status, 'ineligible')

    def test_donor_home_template_renders_readonly_last_donation_when_donations_exist(self):
        # Increment total donation count with a donation record
        donation_history_table.objects.create(
            DONOR=self.donor,
            donation_date=datetime.date.today(),
            blood_group='O+',
            units_donated='350',
            donation_type='Whole Blood'
        )
        self.donor.last_donation_date = datetime.date.today()
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        self.client.force_login(self.user)
        response = self.client.get('/myapp/donor_home/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')

        # Check for readonly attribute and system recorded indicator
        self.assertIn('System Recorded', content)
        self.assertIn('cannot be edited', content)
        self.assertIn('id="edit_last_donation"', content)
        self.assertIn('readonly', content)

    def test_patient_home_template_renders_readonly_last_donation_when_donations_exist(self):
        # Patient with dual role (donor) has donation history
        group_p, _ = Group.objects.get_or_create(name='patient')
        self.user.groups.add(group_p)
        patient_table.objects.create(
            LOGIN=self.user,
            USER=self.utab,
            name='Lock Donor',
            dob=datetime.date(1995, 5, 20),
            blood_group='O+',
            address='Kozhikode, Kerala'
        )
        donation_history_table.objects.create(
            DONOR=self.donor,
            donation_date=datetime.date.today(),
            blood_group='O+',
            units_donated='350',
            donation_type='Whole Blood'
        )
        self.donor.last_donation_date = datetime.date.today()
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        self.client.force_login(self.user)
        response = self.client.get('/myapp/patient_home/')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')

        self.assertIn('System Recorded', content)
        self.assertIn('cannot be edited', content)
        self.assertIn('id="edit_last_donation"', content)
        self.assertIn('readonly', content)


class BloodBankInventoryUnitsAndMlConversionTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Blood bank user
        self.bb_user = User.objects.create_user(username='bb_conv_user', password='Password@123', email='bb_conv@example.com')
        bb_grp, _ = Group.objects.get_or_create(name='blood_bank')
        self.bb_user.groups.add(bb_grp)
        self.bb = blood_banks_table.objects.create(
            LOGIN=self.bb_user, blood_bank_name='Conversion Blood Bank',
            license_number='LIC-CONV-01', address='Kozhikode, Kerala', contact_person='Manager Sam',
            phone=9876543230, email='bb_conv@example.com', status='active'
        )

        # Hospital
        self.h_user = User.objects.create_user(username='hosp_conv_user', password='Password@123', email='hosp_conv@example.com')
        h_grp, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(h_grp)
        self.h_utab = user_table.objects.create(
            LOGIN=self.h_user, name='City Hospital', email='hosp_conv@example.com',
            phone=9876543231, role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hosp = hospitl_table.objects.create(
            LOGIN=self.h_user, USER=self.h_utab, hospital_name='City Hospital',
            license_number='LIC-HOSP-CONV', address='Kozhikode, Kerala', contact_person='Dr. Nair',
            phone=9876543231, email='hosp_conv@example.com', status='active'
        )

        # Patient
        self.p_user = User.objects.create_user(username='pat_conv_user', password='Password@123', email='pat_conv@example.com')
        p_grp, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(p_grp)
        self.p_utab = user_table.objects.create(
            LOGIN=self.p_user, name='Patient Anu', email='pat_conv@example.com',
            phone=9876543232, role='patient', status='active', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user, USER=self.p_utab, HOSPITAL=self.hosp,
            name='Patient Anu', blood_group='A+', address='Kozhikode, Kerala'
        )

        # Donor
        self.d_user = User.objects.create_user(username='donor_conv_user', password='Password@123', email='donor_conv@example.com')
        d_grp, _ = Group.objects.get_or_create(name='donor')
        self.d_user.groups.add(d_grp)
        self.d_utab = user_table.objects.create(
            LOGIN=self.d_user, name='Donor Tom', email='donor_conv@example.com',
            phone=9876543233, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.d_user, USER=self.d_utab, dob=datetime.date(1996, 5, 12),
            blood_group='A+', address='Kozhikode, Kerala', eligibility_status='eligible'
        )

    def test_unit_and_ml_helper_conversions(self):
        from myapp.views import format_units, parse_units_required, convert_to_units
        
        # Test format_units
        self.assertEqual(format_units(1.0), '1')
        self.assertEqual(format_units(1.2857), '1.29')
        self.assertEqual(format_units(2.5), '2.5')
        self.assertEqual(format_units(0.0), '0')

        # Test parse_units_required: 1 unit = 350 ml
        self.assertEqual(parse_units_required('1 Unit'), 1.0)
        self.assertEqual(parse_units_required('2 Units'), 2.0)
        self.assertEqual(parse_units_required('350 ml'), 1.0)
        self.assertEqual(parse_units_required('700 ml'), 2.0)
        self.assertEqual(parse_units_required('500 ml'), 1.43)
        self.assertEqual(parse_units_required('350'), 1.0)

        # Test convert_to_units
        units, display = convert_to_units('350', 'ml')
        self.assertEqual(units, 1.0)
        self.assertEqual(display, '350 ml')

        units, display = convert_to_units('450', 'ml')
        self.assertEqual(units, 1.29)
        self.assertEqual(display, '450 ml')

        units, display = convert_to_units('1', 'unit')
        self.assertEqual(units, 1.0)
        self.assertEqual(display, '350 ml')

        units, display = convert_to_units('2', 'unit')
        self.assertEqual(units, 2.0)
        self.assertEqual(display, '700 ml')

    def test_blood_request_in_ml_decreases_inventory_in_units(self):
        inv_a = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='A+', units_available='5', last_updated='2026-10-01 10:00:00'
        )

        # Blood request specifying volume in ml (700 ml = 2 units)
        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            blood_group='A+',
            units_required='700 ml',
            emergency='no',
            description='Surgery blood need',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-10-01'
        )

        self.client.force_login(self.bb_user)
        res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': req.id
        })
        self.assertRedirects(res, '/myapp/bloodbank_home/')

        # Inventory must be decreased by 2 units (from 5 to 3)
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '3')

        # Request status must be DISPATCHED
        req.refresh_from_db()
        self.assertEqual(req.request_status, 'DISPATCHED')

        # Allocation record created
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=req, BLOOD_BANK=self.bb).first()
        self.assertIsNotNone(alloc)
        self.assertEqual(alloc.units_allocated, 2)
        self.assertEqual(alloc.status, 'RESERVED')

    def test_blood_request_in_decimal_ml_decreases_inventory_in_decimal_units(self):
        inv_b = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='B+', units_available='4', last_updated='2026-10-01 10:00:00'
        )

        # 500 ml = 500 / 350.0 = 1.43 units
        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            blood_group='B+',
            units_required='500 ml',
            emergency='no',
            description='Pediatric transfusion',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-10-01'
        )

        self.client.force_login(self.bb_user)
        res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': req.id
        })
        self.assertRedirects(res, '/myapp/bloodbank_home/')

        # Inventory: 4 - 1.43 = 2.57 units
        inv_b.refresh_from_db()
        self.assertEqual(inv_b.units_available, '2.57')

    def test_blood_request_in_units_decreases_inventory_in_units(self):
        inv_o = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='O+', units_available='3', last_updated='2026-10-01 10:00:00'
        )

        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            blood_group='O+',
            units_required='2 Units',
            emergency='no',
            description='Accident trauma',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-10-01'
        )

        self.client.force_login(self.bb_user)
        res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': req.id
        })
        self.assertRedirects(res, '/myapp/bloodbank_home/')

        # Inventory: 3 - 2 = 1 unit
        inv_o.refresh_from_db()
        self.assertEqual(inv_o.units_available, '1')

    def test_bloodbank_accept_blood_request_view_decreases_inventory(self):
        inv_a = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='A+', units_available='3', last_updated='2026-10-01 10:00:00'
        )

        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            blood_group='A+',
            units_required='350 ml',
            emergency='no',
            description='Direct acceptance test',
            location='Kozhikode, Kerala',
            request_status='APPROVED',
            created_at='2026-10-01'
        )

        self.client.force_login(self.bb_user)
        res = self.client.post('/myapp/accept_blood_request/', {
            'request_id': req.id
        })
        self.assertRedirects(res, '/myapp/bloodbank_home/')

        # 350 ml = 1 unit; 3 - 1 = 2 units
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '2')
        req.refresh_from_db()
        self.assertEqual(req.request_status, 'DISPATCHED')

    def test_bloodbank_appointment_donation_in_ml_increments_inventory_in_decimal_units(self):
        inv_a = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='A+', units_available='1', last_updated='2026-10-01 10:00:00'
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=self.d_utab, BLOOD_BANK=self.bb, appointment_date=tomorrow,
            time_slot='11:00 AM - 12:00 PM', purpose='Voluntary Blood Donation', status='APPROVED'
        )

        self.client.force_login(self.bb_user)
        res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '450',
            'unit_type': 'ml'
        })
        self.assertRedirects(res, '/myapp/bloodbank_home/?tab=appointments')

        # 450 ml = 1.29 units; 1 + 1.29 = 2.29 units
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '2.29')

        # Donor history recorded with original volume
        hist = donation_history_table.objects.filter(DONOR=self.donor).first()
        self.assertIsNotNone(hist)
        self.assertEqual(hist.units_donated, '450')

    def test_bloodbank_appointment_donation_in_units_increments_inventory(self):
        inv_a = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='A+', units_available='1', last_updated='2026-10-01 10:00:00'
        )

        tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        appt = appointment_table.objects.create(
            USER=self.d_utab, BLOOD_BANK=self.bb, appointment_date=tomorrow,
            time_slot='02:00 PM - 03:00 PM', purpose='Voluntary Blood Donation', status='APPROVED'
        )

        self.client.force_login(self.bb_user)
        res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '2',
            'unit_type': 'unit'
        })
        self.assertRedirects(res, '/myapp/bloodbank_home/?tab=appointments')

        # 2 units added; 1 + 2 = 3 units
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '3')

    def test_hospital_returning_unused_blood_restores_inventory_with_decimals(self):
        inv_a = blood_inventory_table.objects.create(
            BLOOD_BANK=self.bb, blood_group='A+', units_available='2.57', last_updated='2026-10-01 10:00:00'
        )

        req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hosp,
            blood_group='A+',
            units_required='1 Unit',
            emergency='no',
            description='Pre-op reserve',
            location='Kozhikode, Kerala',
            request_status='DISPATCHED',
            created_at='2026-10-01'
        )

        alloc = blood_allocation_table.objects.create(
            BLOOD_REQUEST=req,
            BLOOD_BANK=self.bb,
            blood_group='A+',
            units_allocated=1,
            status='RESERVED',
            notes='Reserved for surgery'
        )

        bag = transfusion_table.objects.create(
            BLOOD_REQUEST=req,
            donor_id='BB-001',
            blood_bag_id='BB-BAG-9999-01',
            quantity='1 Unit',
            transfusion_date=datetime.date.today(),
            staff_name='Staff',
            clinical_notes='Draft bag'
        )

        self.client.force_login(self.h_user)
        res = self.client.post('/myapp/hospital_return_blood/', {
            'request_id': req.id,
            'blood_bag_id': bag.blood_bag_id,
            'reason': 'Patient stabilized without transfusion'
        })
        self.assertRedirects(res, '/myapp/hospital_dashboard/')

        # 2.57 + 1 = 3.57 units restored
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.units_available, '3.57')


class HospitalApproveAndTrackingTimelineTests(TestCase):
    def setUp(self):
        # Setup hospital user
        self.h_user = User.objects.create_user(username='testhosp', password='Password@123', email='hosp@hospital.com')
        self.h_user_tab = user_table.objects.create(
            LOGIN=self.h_user, name='Test Hosp', email='hosp@hospital.com',
            phone=9876543210, role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user, USER=self.h_user_tab,
            hospital_name='Apollo Test Hospital',
            license_number='LIC-HOSP-001',
            address='Kozhikode, Kerala',
            contact_person='Dr. Smith',
            phone=9876543210,
            email='hosp@hospital.com',
            status='active'
        )

        # Setup patient requester user
        self.p_user = User.objects.create_user(username='patientalice', password='Password@123', email='alice@patient.com')
        self.p_user_tab = user_table.objects.create(
            LOGIN=self.p_user, name='Patient Alice', email='alice@patient.com',
            phone=9876543211, role='patient', status='active', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user, USER=self.p_user_tab,
            name='Patient Alice', dob='2000-01-01', blood_group='A+', address='Kozhikode, Kerala'
        )

        # Setup donor requester user
        self.d_user = User.objects.create_user(username='donorbob', password='Password@123', email='bob@donor.com')
        self.d_user_tab = user_table.objects.create(
            LOGIN=self.d_user, name='Donor Bob', email='bob@donor.com',
            phone=9876543212, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.d_user, USER=self.d_user_tab,
            dob=datetime.date(1995, 1, 1),
            blood_group='O+', address='Kozhikode, Kerala', eligibility_status='eligible'
        )
        self.donor_patient = patient_table.objects.create(
            LOGIN=self.d_user, USER=self.d_user_tab,
            name='Donor Bob', dob='1995-01-01', blood_group='O+', address='Kozhikode, Kerala'
        )

        # Create pending blood request by patient
        self.req_patient = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='A+',
            units_required='2 Units',
            location='Kozhikode',
            description='Urgent blood required',
            request_status='PENDING'
        )

        # Create pending blood request by donor
        self.req_donor = blood_requests_table.objects.create(
            PATIENT=self.donor_patient,
            HOSPITAL=self.hospital,
            blood_group='O+',
            units_required='1 Unit',
            location='Kozhikode',
            description='Family requirement',
            request_status='PENDING'
        )

    def test_hospital_approve_and_publish_request_sets_status_and_verified_at(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_approve_request/', {
            'request_id': self.req_patient.id,
            'remarks': 'Verified medical prescription'
        })
        self.assertRedirects(response, '/myapp/hospital_dashboard/')
        self.req_patient.refresh_from_db()
        self.assertEqual(self.req_patient.request_status, 'APPROVED')
        self.assertIsNotNone(self.req_patient.verified_at)
        self.assertEqual(self.req_patient.verified_at, datetime.date.today().strftime('%Y-%m-%d'))
        self.assertIn('Verified medical prescription', self.req_patient.description)

    def test_hospital_approve_via_ajax(self):
        self.client.force_login(self.h_user)
        response = self.client.post('/myapp/hospital_approve_request/', {
            'request_id': self.req_donor.id,
            'remarks': 'Approved via portal'
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'success')
        self.assertEqual(data['request_status'], 'APPROVED')
        self.req_donor.refresh_from_db()
        self.assertEqual(self.req_donor.request_status, 'APPROVED')

    def test_patient_tracking_timeline_ticks_hospital_verification_and_broadcast(self):
        # Initially pending
        self.client.force_login(self.p_user)
        res_pending = self.client.get('/myapp/patient_home/')
        self.assertContains(res_pending, 'timeline-badge in-progress')

        # Hospital approves and publishes
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_approve_request/', {
            'request_id': self.req_patient.id,
            'remarks': 'Verified prescription and blood match'
        })

        # Requester views patient_home tracking
        self.client.force_login(self.p_user)
        res_approved = self.client.get('/myapp/patient_home/')
        content = res_approved.content.decode('utf-8')

        # Check badge 2 (Hospital Verification) has completed class and checkmark
        self.assertIn('id="timeline-badge-2"', content)
        self.assertIn('HOSPITAL VERIFIED', content)
        self.assertIn('id="timeline-badge-3"', content)
        self.assertIn('BROADCASTED TO DONORS', content)

        # Check that checkmark icons are present in timeline badges
        self.assertIn('<i class="bi bi-check-lg"></i>', content)

    def test_donor_tracking_timeline_ticks_hospital_verification_and_broadcast(self):
        # Hospital approves donor's request
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_approve_request/', {
            'request_id': self.req_donor.id,
            'remarks': 'Verified for donor family'
        })

        # Donor views donor_home tracking
        self.client.force_login(self.d_user)
        res_approved = self.client.get('/myapp/donor_home/')
        content = res_approved.content.decode('utf-8')

        # Check badge 2 and badge 3
        self.assertIn('id="timeline-badge-2"', content)
        self.assertIn('HOSPITAL VERIFIED', content)
        self.assertIn('id="timeline-badge-3"', content)
        self.assertIn('BROADCASTED TO DONORS', content)
        self.assertIn('<i class="bi bi-check-lg"></i>', content)

    def test_api_track_request_status_returns_verified_status(self):
        # Approve request
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_approve_request/', {
            'request_id': self.req_patient.id,
            'remarks': 'Verified'
        })

        # Request status via API
        self.client.force_login(self.p_user)
        response = self.client.get(f'/myapp/api/track_request_status/{self.req_patient.id}/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'success')
        self.assertTrue(data['is_verified'])
        self.assertEqual(data['request_status'], 'APPROVED')
        self.assertEqual(data['verified_at'], datetime.date.today().strftime('%Y-%m-%d'))


class DonorAssignmentTransfusionAndBloodBankRemainingSupplyTests(TestCase):
    def setUp(self):
        # Patient
        self.p_user = User.objects.create_user(username='assign_patient', password='Password@123', email='apat@example.com')
        p_grp, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(p_grp)
        self.p_utab = user_table.objects.create(LOGIN=self.p_user, name='Assign Patient', email='apat@example.com', phone=9876543210, role='patient', status='active', created_at=datetime.date.today())
        self.patient = patient_table.objects.create(LOGIN=self.p_user, USER=self.p_utab, name='Assign Patient', blood_group='B+', address='Calicut')

        # Hospital
        self.h_user = User.objects.create_user(username='assign_hospital', password='Password@123', email='ahosp@example.com')
        h_grp, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(h_grp)
        self.h_utab = user_table.objects.create(LOGIN=self.h_user, name='Al shifa Hospital', email='ahosp@example.com', phone=9876543211, role='hospital', status='active', created_at=datetime.date.today())
        self.hospital = hospitl_table.objects.create(LOGIN=self.h_user, USER=self.h_utab, hospital_name='Al shifa Hospital Mukkam', license_number='HOSP-8899', address='Mukkam, Calicut', contact_person='Dr. Rashid', phone=9876543211, email='ahosp@example.com', status='active')

        # Donor 1
        self.d1_user = User.objects.create_user(username='assign_donor1', password='Password@123', email='adonor1@example.com')
        d_grp, _ = Group.objects.get_or_create(name='donor')
        self.d1_user.groups.add(d_grp)
        self.d1_utab = user_table.objects.create(LOGIN=self.d1_user, name='Donor One', email='adonor1@example.com', phone=9876543212, role='donor', status='active', created_at=datetime.date.today())
        self.donor1 = donor_table.objects.create(LOGIN=self.d1_user, USER=self.d1_utab, dob=datetime.date(1995, 6, 10), blood_group='B+', address='Mukkam', eligibility_status='eligible')

        # Blood Bank
        self.bb_user = User.objects.create_user(username='assign_bb', password='Password@123', email='abb@example.com')
        bb_grp, _ = Group.objects.get_or_create(name='bloodbank')
        self.bb_user.groups.add(bb_grp)
        self.bloodbank = blood_banks_table.objects.create(LOGIN=self.bb_user, blood_bank_name='Central Blood Bank', license_number='BB-9988', address='Calicut', contact_person='Officer John', phone=9876543213, email='abb@example.com', status='active')
        
        # Blood Bank inventory: 10 units of B+
        self.inv_bp = blood_inventory_table.objects.create(BLOOD_BANK=self.bloodbank, blood_group='B+', units_available='10', last_updated='2026-10-05 10:00:00')

        # Blood Request: 2 Units of B+
        self.req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='B+',
            units_required='2 Units',
            location='Mukkam ICU',
            description='Urgent transfusion needed',
            request_status='APPROVED',
            emergency='yes',
            created_at='2026-10-05',
            verified_at='2026-10-05',
            patient_name='Assign Patient',
            required_date=datetime.date.today()
        )

        # Donor 1 accepted the request
        self.resp1 = donor_response_table.objects.create(
            BLOOD_REQUEST=self.req,
            DONOR=self.donor1,
            response_status='ACCEPTED',
            response_time='2026-10-05 09:00:00'
        )

    def test_banner_and_track_requests_link_removed(self):
        # Patient home
        self.client.force_login(self.p_user)
        p_res = self.client.get('/myapp/patient_home/')
        p_html = p_res.content.decode('utf-8')
        self.assertNotIn('Blood Request Verified & Broadcasted to Donors', p_html)
        self.assertNotIn('Track Requests &rarr;', p_html)
        self.assertNotIn('Track Requests →', p_html)

        # Donor home
        self.client.force_login(self.d1_user)
        d_res = self.client.get('/myapp/donor_home/')
        d_html = d_res.content.decode('utf-8')
        self.assertNotIn('Blood Request Verified & Broadcasted to Donors', d_html)
        self.assertNotIn('Hospital Verified & Broadcasting to Donors', d_html)
        self.assertNotIn('Track Requests &rarr;', d_html)
        self.assertNotIn('Track Requests →', d_html)

    def test_donor_assignment_verifies_transfusion_request(self):
        # Assign donor 1 from hospital dashboard
        self.client.force_login(self.h_user)
        assign_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'assign_donor',
            'response_id': self.resp1.id
        })
        self.assertRedirects(assign_res, '/myapp/hospital_dashboard/')

        # Donor response status is ASSIGNED
        self.resp1.refresh_from_db()
        self.assertEqual(self.resp1.response_status, 'ASSIGNED')

        # Transfusion table has verified record for this donor
        tx = transfusion_table.objects.filter(BLOOD_REQUEST=self.req, donor_id=f"DONOR{self.donor1.id:03d}").first()
        self.assertIsNotNone(tx)
        self.assertEqual(tx.quantity, '1 Unit')
        self.assertIn('Verified: Assigned Donor', tx.clinical_notes)

        # Hospital dashboard transfusion_eligible shows this draft
        h_res = self.client.get('/myapp/hospital_dashboard/')
        eligible = [r for r in h_res.context['transfusion_eligible'] if r.id == self.req.id]
        self.assertEqual(len(eligible), 1)
        self.assertTrue(eligible[0].has_drafts)
        self.assertEqual(len(eligible[0].draft_transfusions), 1)
        self.assertEqual(eligible[0].draft_transfusions[0].donor_id, f"DONOR{self.donor1.id:03d}")

    def test_bloodbank_supplies_only_remaining_units_when_donor_assigned(self):
        # 1. Assign donor 1 (covers 1 of 2 units)
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_dashboard/', {
            'action': 'assign_donor',
            'response_id': self.resp1.id
        })

        # 2. Blood bank checks bloodbank_home
        self.client.force_login(self.bb_user)
        bb_res = self.client.get('/myapp/bloodbank_home/')
        self.assertEqual(bb_res.status_code, 200)

        # Find req in pending_requests
        req_item = [r for r in bb_res.context['pending_requests'] if r.id == self.req.id][0]
        self.assertEqual(req_item.assigned_donor_count, 1)
        self.assertEqual(req_item.remaining_units, '1')
        self.assertEqual(req_item.remaining_units_float, 1.0)
        self.assertFalse(req_item.is_fully_assigned)

        # HTML shows remaining units
        content = bb_res.content.decode('utf-8')
        self.assertIn('1 unit remaining', content)

        # 3. Blood bank supplies blood (request needed 2, but 1 is assigned -> only 1 unit should be supplied)
        supply_res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(supply_res, '/myapp/bloodbank_home/')

        # 4. Verify inventory deducted by ONLY 1 unit (10 - 1 = 9)
        self.inv_bp.refresh_from_db()
        self.assertEqual(self.inv_bp.units_available, '9')

        # 5. Verify allocation was created for only 1 unit
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bloodbank).first()
        self.assertIsNotNone(alloc)
        self.assertEqual(alloc.units_allocated, 1)

        # 6. Verify transfusion records: 1 verified assigned donor + 1 blood bank draft = 2 total units
        tx_all = list(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).order_by('id'))
        self.assertEqual(len(tx_all), 2)
        self.assertEqual(tx_all[0].donor_id, f"DONOR{self.donor1.id:03d}")
        self.assertIn('Verified', tx_all[0].clinical_notes)
        self.assertEqual(tx_all[1].donor_id, f"BB-{self.bloodbank.id:03d}")
        self.assertIn('Draft: Fulfilled by', tx_all[1].clinical_notes)

    def test_bloodbank_cannot_over_supply_when_fully_assigned(self):
        # Create second donor who also accepts and is assigned for the 2-unit request
        d2_user = User.objects.create_user(username='assign_donor2', password='Password@123', email='adonor2@example.com')
        d2_user.groups.add(Group.objects.get(name='donor'))
        d2_utab = user_table.objects.create(LOGIN=d2_user, name='Donor Two', email='adonor2@example.com', phone=9876543214, role='donor', status='active', created_at=datetime.date.today())
        donor2 = donor_table.objects.create(LOGIN=d2_user, USER=d2_utab, dob=datetime.date(1996, 7, 12), blood_group='B+', address='Mukkam', eligibility_status='eligible')
        resp2 = donor_response_table.objects.create(BLOOD_REQUEST=self.req, DONOR=donor2, response_status='ACCEPTED', response_time='2026-10-05 09:30:00')

        # Assign both donors
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_dashboard/', {'action': 'assign_donor', 'response_id': self.resp1.id})
        self.client.post('/myapp/hospital_dashboard/', {'action': 'assign_donor', 'response_id': resp2.id})

        # Blood bank views dashboard
        self.client.force_login(self.bb_user)
        bb_res = self.client.get('/myapp/bloodbank_home/')
        req_item = [r for r in bb_res.context['pending_requests'] if r.id == self.req.id][0]
        self.assertEqual(req_item.assigned_donor_count, 2)
        self.assertEqual(req_item.remaining_units, '0')
        self.assertTrue(req_item.is_fully_assigned)

        content = bb_res.content.decode('utf-8')
        self.assertIn('Donors Assigned', content)

        # Attempting to fulfill request when remaining is 0 should NOT deduct inventory
        post_res = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(post_res, '/myapp/bloodbank_home/')

        self.inv_bp.refresh_from_db()
        self.assertEqual(self.inv_bp.units_available, '10')  # 0 deducted
        self.assertFalse(blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bloodbank).exists())

    def test_donors_and_bloodbank_units_added_line_by_line_with_bloodbank_under_donors(self):
        # 1. Assign donor 1
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_dashboard/', {'action': 'assign_donor', 'response_id': self.resp1.id})

        # 2. Blood bank supplies remaining unit
        self.client.force_login(self.bb_user)
        self.client.post('/myapp/bloodbank_home/', {'action': 'fulfill_request', 'request_id': self.req.id})

        # 3. Patient checks timeline
        self.client.force_login(self.p_user)
        p_res = self.client.get('/myapp/patient_home/')
        self.assertEqual(p_res.status_code, 200)
        p_html = p_res.content.decode('utf-8')

        # Verify donor and blood bank are both rendered
        self.assertIn('Donor One', p_html)
        self.assertIn('Central Blood Bank', p_html)
        self.assertIn('Supplied by Blood Bank', p_html)

        # Verify blood bank unit is added UNDER the accepted donor (donor index < blood bank index)
        donor_idx = p_html.index('Donor One')
        bb_idx = p_html.index('Central Blood Bank')
        self.assertLess(donor_idx, bb_idx, "Blood bank unit must be added under the accepted donor")

        # 4. Donor checks timeline
        self.client.force_login(self.d1_user)
        d_res = self.client.get('/myapp/donor_home/')
        self.assertEqual(d_res.status_code, 200)
        d_html = d_res.content.decode('utf-8')
        self.assertIn('Donor One', d_html)
        self.assertIn('Central Blood Bank', d_html)
        d_donor_idx = d_html.index('Donor One')
        d_bb_idx = d_html.index('Central Blood Bank')
        self.assertLess(d_donor_idx, d_bb_idx, "Blood bank unit must be added under the accepted donor in donor home")

        # 5. Hospital dashboard drafts order check: donor first, blood bank under
        self.client.force_login(self.h_user)
        h_res = self.client.get('/myapp/hospital_dashboard/')
        eligible = [r for r in h_res.context['transfusion_eligible'] if r.id == self.req.id][0]
        self.assertEqual(len(eligible.draft_transfusions), 2)
        self.assertEqual(eligible.draft_transfusions[0].donor_id, f"DONOR{self.donor1.id:03d}")
        self.assertTrue(eligible.draft_transfusions[1].donor_id.startswith('BB-'))

    def test_donor_transfused_first_then_bloodbank_added_and_transfusion_history_visible(self):
        # Setup: req requires 2 units
        # 1. Transfuse donor 1 first (1 unit)
        self.client.force_login(self.h_user)
        save_res = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.req.id,
            'action_type': 'save',
            'donor_id': [f"DONOR{self.donor1.id:03d}"],
            'blood_bag_id': [f"BAG-ASSIGNED-{self.donor1.id:03d}-{self.req.id:04d}"],
            'quantity': ['1 Unit'],
            'staff_name': 'Dr. Test Staff',
            'clinical_notes': 'Donor 1 transfused successfully.'
        })
        self.assertRedirects(save_res, '/myapp/hospital_dashboard/')

        # 2. Since 1 unit of 2 required units was transfused, the request remains APPROVED (active)
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'APPROVED')

        # 3. Donor 1 response status is now DONATED and donation history is recorded
        self.resp1.refresh_from_db()
        self.assertEqual(self.resp1.response_status, 'DONATED')
        self.assertTrue(donation_history_table.objects.filter(DONOR=self.donor1, BLOOD_REQUEST=self.req).exists())

        # 4. Now blood bank supplies the remaining 1 unit to this single blood request
        self.client.force_login(self.bb_user)
        bb_post = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(bb_post, '/myapp/bloodbank_home/')

        # 5. Check hospital dashboard:
        # - Transfusion eligible has this request with donor 1 first and blood bank unit underneath
        self.client.force_login(self.h_user)
        h_res = self.client.get('/myapp/hospital_dashboard/')
        self.assertEqual(h_res.status_code, 200)

        eligible = [r for r in h_res.context['transfusion_eligible'] if r.id == self.req.id][0]
        self.assertEqual(len(eligible.draft_transfusions), 2)
        # Donor 1 (transfused first) is at index 0
        self.assertEqual(eligible.draft_transfusions[0].donor_name, 'Donor One')
        # Blood Bank unit is at index 1 (underneath donor 1)
        self.assertTrue(eligible.draft_transfusions[1].donor_id.startswith('BB-'))

        # - Transfusion history in hospital shows Donor 1 with name and Donated & Transfused
        tx_records = h_res.context['transfusion_records']
        d1_tx = [tx for tx in tx_records if tx.donor_id == f"DONOR{self.donor1.id:03d}"][0]
        self.assertEqual(d1_tx.donor_display_name, 'Donor One')
        self.assertEqual(d1_tx.donor_blood_group, 'B+')
        self.assertFalse(d1_tx.is_draft)

        # - Accepted donors list has Donor 1 with status DONATED and donated_donors_count == 1
        self.assertEqual(h_res.context['donated_donors_count'], 1)
        h_html = h_res.content.decode('utf-8')
        self.assertIn('Donor One', h_html)
        self.assertIn('Donated & Transfused', h_html)
        self.assertIn('Central Blood Bank', h_html)

    def test_record_assigned_donation_creates_donation_record_and_transfusion(self):
        # 1. Hospital assigns donor 1
        self.client.force_login(self.h_user)
        assign_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'assign_donor',
            'response_id': self.resp1.id
        })
        self.assertRedirects(assign_res, '/myapp/hospital_dashboard/')
        self.resp1.refresh_from_db()
        self.assertEqual(self.resp1.response_status, 'ASSIGNED')

        # 2. Check dashboard contains "Donation Record" button for this assigned donor
        h_res = self.client.get('/myapp/hospital_dashboard/?tab=accepted-donors')
        self.assertEqual(h_res.status_code, 200)
        self.assertContains(h_res, 'Donation Record')
        self.assertContains(h_res, 'openRecordDonationModal')

        # 3. Hospital records donation for the assigned donor
        record_res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'record_assigned_donation',
            'response_id': self.resp1.id,
            'units_donated': '1 Unit',
            'blood_bag_id': 'BAG-DONATION-RECORD-001',
            'staff_name': 'Dr. Nurse Staff',
            'clinical_notes': 'Donation procedure completed and recorded.'
        })
        self.assertRedirects(record_res, '/myapp/hospital_dashboard/?tab=accepted-donors')

        # 4. Verify donation_history_table record was created
        d_record = donation_history_table.objects.filter(DONOR=self.donor1, BLOOD_REQUEST=self.req).first()
        self.assertIsNotNone(d_record)
        self.assertEqual(d_record.units_donated, '1 Unit')
        self.assertEqual(d_record.blood_group, 'B+')

        # 5. Verify donor response status updated to DONATED
        self.resp1.refresh_from_db()
        self.assertEqual(self.resp1.response_status, 'DONATED')

        # 6. Verify donor profile updated
        self.donor1.refresh_from_db()
        self.assertEqual(self.donor1.eligibility_status, 'ineligible')
        self.assertEqual(self.donor1.last_donation_date, datetime.date.today())

        # 7. Verify transfusion log recorded
        tx = transfusion_table.objects.filter(BLOOD_REQUEST=self.req, blood_bag_id='BAG-DONATION-RECORD-001').first()
        self.assertIsNotNone(tx)
        self.assertEqual(tx.staff_name, 'Dr. Nurse Staff')

        # 8. Verify donor portal displays donation in Donation History
        self.client.force_login(self.d1_user)
        donor_home_res = self.client.get('/myapp/donor_home/')
        self.assertEqual(donor_home_res.status_code, 200)
        self.assertContains(donor_home_res, 'Completed')
        self.assertIn(d_record, donor_home_res.context['donations'])

        # 9. Verify hospital dashboard Accepted Donors tab renders "Donation Record" as non-clickable text for donated donor
        self.client.force_login(self.h_user)
        h_res_donated = self.client.get('/myapp/hospital_dashboard/?tab=accepted-donors')
        self.assertEqual(h_res_donated.status_code, 200)
        self.assertContains(h_res_donated, 'Donation Record')
        self.assertNotContains(h_res_donated, 'onclick="openDonorHistoryModal')


class AdminDeleteBloodRequestDonorCleanupTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Admin user
        self.admin_user = User.objects.create_user(username='admin_tester', password='Password@123', is_staff=True)
        admin_group, _ = Group.objects.get_or_create(name='admin')
        self.admin_user.groups.add(admin_group)

        # Patient user & profile
        self.p_user = User.objects.create_user(username='patient_tester', password='Password@123')
        p_group, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(p_group)
        self.p_profile = user_table.objects.create(
            LOGIN=self.p_user, name='Patient Tester', email='patient@test.com', phone=9876543211,
            role='patient', status='active', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user, USER=self.p_profile, name='Patient Tester', dob=datetime.date(1990, 1, 1),
            blood_group='A+', address='Kozhikode, Kerala'
        )

        # Hospital user & profile
        self.h_user = User.objects.create_user(username='hosp_tester', password='Password@123')
        h_group, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(h_group)
        self.h_profile = user_table.objects.create(
            LOGIN=self.h_user, name='City Hospital', email='hospital@test.com', phone=9876543212,
            role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user, USER=self.h_profile, hospital_name='City Hospital', license_number='LIC-100',
            address='Kozhikode, Kerala', contact_person='Dr. John', phone=9876543212, email='hospital@test.com',
            status='active', has_blood_bank='no'
        )

        # Donor user & profile
        self.d_user = User.objects.create_user(username='donor_tester', password='Password@123')
        d_group, _ = Group.objects.get_or_create(name='donor')
        self.d_user.groups.add(d_group)
        self.d_profile = user_table.objects.create(
            LOGIN=self.d_user, name='Donor Tester', email='donor@test.com', phone=9876543213,
            role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.d_user, USER=self.d_profile, dob=datetime.date(1995, 5, 5),
            blood_group='A+', address='Kozhikode, Kerala', last_donation_date=None, eligibility_status='eligible'
        )

        # Blood bank user & profile
        self.bb_user = User.objects.create_user(username='bb_tester', password='Password@123')
        bb_group, _ = Group.objects.get_or_create(name='bloodbank')
        self.bb_user.groups.add(bb_group)
        self.blood_bank = blood_banks_table.objects.create(
            LOGIN=self.bb_user, blood_bank_name='Metro Blood Bank', license_number='BB-100',
            address='Kozhikode, Kerala', contact_person='Officer Smith', phone=9876543214,
            email='bb@test.com', status='active'
        )
        self.bb_inventory = blood_inventory_table.objects.create(
            BLOOD_BANK=self.blood_bank, blood_group='A+', units_available='10',
            last_updated=datetime.date.today().strftime('%Y-%m-%d')
        )

    def test_admin_delete_blood_request_resets_donated_donor_date_history_and_restores_eligibility(self):
        # 1. Create a blood request
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='A+', units_required='1 Unit',
            location='Kozhikode', description='Urgent requirement', request_status='APPROVED',
            emergency='no', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )

        # 2. Donor accepts the request
        resp = donor_response_table.objects.create(
            BLOOD_REQUEST=req, DONOR=self.donor, response_status='ACCEPTED',
            response_time=datetime.date.today().strftime('%Y-%m-%d')
        )

        # 3. Hospital records donation for the assigned donor
        self.client.force_login(self.h_user)
        self.client.post('/myapp/hospital_dashboard/', {
            'action': 'record_assigned_donation',
            'response_id': resp.id,
            'units_donated': '1 Unit',
            'blood_bag_id': f"BAG-{self.donor.id:03d}-{req.id:04d}",
            'staff_name': 'Dr. Nurse',
            'clinical_notes': 'Donated successfully.'
        })

        # Verify donor is now marked as donated, has donation record, last_donation_date is today, ineligible
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.last_donation_date, datetime.date.today())
        self.assertEqual(self.donor.eligibility_status, 'ineligible')
        self.assertTrue(donation_history_table.objects.filter(DONOR=self.donor, BLOOD_REQUEST=req).exists())
        self.assertTrue(donor_response_table.objects.filter(BLOOD_REQUEST=req, response_status='DONATED').exists())
        self.assertTrue(transfusion_table.objects.filter(BLOOD_REQUEST=req).exists())

        # 4. Admin deletes the blood request
        self.client.force_login(self.admin_user)
        del_res = self.client.post('/myapp/admin_requests/', {
            'action': 'delete',
            'request_id': req.id
        })
        self.assertRedirects(del_res, '/myapp/admin_requests/')

        # 5. Verify the blood request is deleted
        self.assertFalse(blood_requests_table.objects.filter(id=req.id).exists())

        # 6. Verify donation history, donor response, and transfusion records for this request are deleted
        self.assertFalse(donation_history_table.objects.filter(BLOOD_REQUEST_id=req.id).exists())
        self.assertFalse(donation_history_table.objects.filter(DONOR=self.donor).exists())
        self.assertFalse(donor_response_table.objects.filter(BLOOD_REQUEST_id=req.id).exists())
        self.assertFalse(transfusion_table.objects.filter(BLOOD_REQUEST_id=req.id).exists())

        # 7. Verify donor's last donation date is deleted (None) and eligibility is restored to 'eligible'
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.last_donation_date)
        self.assertEqual(self.donor.eligibility_status, 'eligible')

        # 8. Donor visits donor_home: verify eligible badge and empty donation history
        self.client.force_login(self.d_user)
        donor_home_res = self.client.get('/myapp/donor_home/')
        self.assertEqual(donor_home_res.status_code, 200)
        self.assertEqual(len(donor_home_res.context['donations']), 0)
        self.assertTrue(donor_home_res.context['is_eligible'])
        self.assertContains(donor_home_res, 'ELIGIBLE')

    def test_admin_delete_blood_request_preserves_prior_donation_and_reverts_last_donation_date(self):
        # 1. Donor had a previous donation 100 days ago
        prior_date = datetime.date.today() - datetime.timedelta(days=100)
        donation_history_table.objects.create(
            DONOR=self.donor, BLOOD_BANK=self.blood_bank, donation_date=prior_date,
            blood_group='A+', units_donated='1', donation_type='Whole Blood'
        )
        self.donor.last_donation_date = prior_date
        self.donor.eligibility_status = 'eligible'
        self.donor.save()

        # 2. New blood request created and donor donates today
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='A+', units_required='1 Unit',
            location='Kozhikode', description='Emergency operation', request_status='APPROVED',
            emergency='yes', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        donation_history_table.objects.create(
            DONOR=self.donor, HOSPITAL=self.hospital, BLOOD_REQUEST=req, donation_date=datetime.date.today(),
            blood_group='A+', units_donated='1', donation_type='Whole Blood'
        )
        donor_response_table.objects.create(
            BLOOD_REQUEST=req, DONOR=self.donor, response_status='DONATED',
            response_time=datetime.date.today().strftime('%Y-%m-%d')
        )
        self.donor.last_donation_date = datetime.date.today()
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        # Verify donor has 2 donations
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor).count(), 2)

        # 3. Admin deletes the new blood request
        self.client.force_login(self.admin_user)
        self.client.post('/myapp/admin_requests/', {
            'action': 'delete',
            'request_id': req.id
        })

        # 4. Verify request is deleted and donor's record for this request is deleted
        self.assertFalse(blood_requests_table.objects.filter(id=req.id).exists())
        self.assertEqual(donation_history_table.objects.filter(DONOR=self.donor).count(), 1)

        # 5. Verify donor's last_donation_date reverted to prior_date and eligibility restored to 'eligible' (100 > 90 days)
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.last_donation_date, prior_date)
        self.assertEqual(self.donor.eligibility_status, 'eligible')

    def test_admin_delete_blood_request_reverts_to_prior_ineligible_if_within_cooldown(self):
        # 1. Donor had a previous donation 20 days ago (still in cooldown)
        prior_date = datetime.date.today() - datetime.timedelta(days=20)
        donation_history_table.objects.create(
            DONOR=self.donor, BLOOD_BANK=self.blood_bank, donation_date=prior_date,
            blood_group='A+', units_donated='1', donation_type='Whole Blood'
        )

        # 2. Second blood request created and donated today
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='A+', units_required='1 Unit',
            location='Kozhikode', description='Second request', request_status='APPROVED',
            emergency='no', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        donation_history_table.objects.create(
            DONOR=self.donor, HOSPITAL=self.hospital, BLOOD_REQUEST=req, donation_date=datetime.date.today(),
            blood_group='A+', units_donated='1', donation_type='Whole Blood'
        )
        self.donor.last_donation_date = datetime.date.today()
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        # 3. Admin deletes the second blood request
        self.client.force_login(self.admin_user)
        self.client.post('/myapp/admin_requests/', {
            'action': 'delete',
            'request_id': req.id
        })

        # 4. Donor's last_donation_date reverts to prior_date, and eligibility remains 'ineligible' (20 < 90)
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.last_donation_date, prior_date)
        self.assertEqual(self.donor.eligibility_status, 'ineligible')

    def test_admin_delete_blood_request_restores_accepted_donor_and_reserved_blood_bank_stock(self):
        # 1. Blood request created
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='A+', units_required='2 Units',
            location='Kozhikode', description='Two units needed', request_status='APPROVED',
            emergency='no', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )

        # 2. Donor accepts request
        donor_resp = donor_response_table.objects.create(
            BLOOD_REQUEST=req, DONOR=self.donor, response_status='ACCEPTED',
            response_time=datetime.date.today().strftime('%Y-%m-%d')
        )

        # 3. Blood bank supplies 1 unit (reserved from inventory)
        self.bb_inventory.units_available = '9'  # 10 - 1
        self.bb_inventory.save()
        alloc = blood_allocation_table.objects.create(
            BLOOD_REQUEST=req, BLOOD_BANK=self.blood_bank, blood_group='A+', units_allocated=1,
            status='RESERVED', notes='Supplied 1 unit'
        )

        # 4. Admin deletes the blood request
        self.client.force_login(self.admin_user)
        self.client.post('/myapp/admin_requests/', {
            'action': 'delete',
            'request_id': req.id
        })

        # 5. Verify donor response deleted and donor is eligible
        self.assertFalse(donor_response_table.objects.filter(id=donor_resp.id).exists())
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.eligibility_status, 'eligible')
        self.assertIsNone(self.donor.last_donation_date)

        # 6. Verify blood bank inventory restored back to 10
        self.bb_inventory.refresh_from_db()
        self.assertEqual(self.bb_inventory.units_available, '10')

        # 7. Verify blood allocation record is deleted
        self.assertFalse(blood_allocation_table.objects.filter(id=alloc.id).exists())

    def test_pre_delete_signal_cleans_up_on_direct_delete(self):
        # 1. Request created, donor accepted and donated
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='A+', units_required='1 Unit',
            location='Kozhikode', description='Direct delete test', request_status='APPROVED',
            emergency='no', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        donor_response_table.objects.create(
            BLOOD_REQUEST=req, DONOR=self.donor, response_status='DONATED',
            response_time=datetime.date.today().strftime('%Y-%m-%d')
        )
        donation_history_table.objects.create(
            DONOR=self.donor, HOSPITAL=self.hospital, BLOOD_REQUEST=req, donation_date=datetime.date.today(),
            blood_group='A+', units_donated='1', donation_type='Whole Blood'
        )
        self.donor.last_donation_date = datetime.date.today()
        self.donor.eligibility_status = 'ineligible'
        self.donor.save()

        # 2. Directly delete via ORM
        req.delete()

        # 3. Signal triggered cleanup: donation history deleted, donor date is None, eligibility restored
        self.assertFalse(donation_history_table.objects.filter(BLOOD_REQUEST_id=req.id).exists())
        self.donor.refresh_from_db()
        self.assertIsNone(self.donor.last_donation_date)
        self.assertEqual(self.donor.eligibility_status, 'eligible')


class AdminHospitalSuspensionAndDonorDisableTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Admin user
        self.admin_user = User.objects.create_user(username='admin_susp_tester', password='Password@123', is_staff=True)
        admin_group, _ = Group.objects.get_or_create(name='admin')
        self.admin_user.groups.add(admin_group)

        # Hospital user & profile
        self.h_user = User.objects.create_user(username='hosp_susp_tester', password='Password@123')
        h_group, _ = Group.objects.get_or_create(name='hospital')
        self.h_user.groups.add(h_group)
        self.h_profile = user_table.objects.create(
            LOGIN=self.h_user, name='City Hospital Susp', email='hosp_susp@test.com', phone=9876543212,
            role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.h_user, USER=self.h_profile, hospital_name='City Hospital Susp', license_number='LIC-SUSP-1',
            address='Kozhikode, Kerala', contact_person='Dr. Susp', phone=9876543212, email='hosp_susp@test.com',
            status='active', has_blood_bank='no'
        )

        # Donor user & profile
        self.d_user = User.objects.create_user(username='donor_dis_tester', password='Password@123')
        d_group, _ = Group.objects.get_or_create(name='donor')
        self.d_user.groups.add(d_group)
        self.d_profile = user_table.objects.create(
            LOGIN=self.d_user, name='Donor Disable Tester', email='donor_dis@test.com', phone=9876543213,
            role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.d_user, USER=self.d_profile, dob=datetime.date(1995, 5, 5),
            blood_group='O+', address='Kozhikode, Kerala', last_donation_date=None, eligibility_status='eligible'
        )

        # Patient user & request for testing request acceptance
        self.p_user = User.objects.create_user(username='patient_for_donor_test', password='Password@123')
        p_group, _ = Group.objects.get_or_create(name='patient')
        self.p_user.groups.add(p_group)
        self.p_profile = user_table.objects.create(
            LOGIN=self.p_user, name='Patient Test', email='patient_test@test.com', phone=9876543211,
            role='patient', status='active', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.p_user, USER=self.p_profile, name='Patient Test', dob=datetime.date(1990, 1, 1),
            blood_group='O+', address='Kozhikode, Kerala'
        )

    def test_admin_suspend_and_reactivate_hospital(self):
        # 1. Admin disables/suspends active hospital using action='disable'
        self.client.force_login(self.admin_user)
        res = self.client.post('/myapp/admin_hospitals/', {
            'hospital_id': self.hospital.id,
            'action': 'disable'
        })
        self.assertRedirects(res, '/myapp/admin_hospitals/')

        # 2. Hospital status is suspended/disabled
        self.hospital.refresh_from_db()
        self.hospital.USER.refresh_from_db()
        self.assertEqual(self.hospital.status, 'suspended')
        self.assertEqual(self.hospital.USER.status, 'suspended')

        # 3. Disabled hospital cannot log in
        self.client.logout()
        login_res = self.client.post('/myapp/login_get/', {
            'username': 'hosp_susp_tester',
            'password': 'Password@123'
        }, follow=True)
        self.assertContains(login_res, 'suspended')
        self.assertFalse(login_res.context['user'].is_authenticated)

        # 4. If an active session accesses dashboard, access is denied
        self.client.force_login(self.h_user)
        dash_res = self.client.get('/myapp/hospital_dashboard/', follow=True)
        self.assertFalse(dash_res.context['user'].is_authenticated)

        # 5. Admin enables/reactivates the hospital using action='enable'
        self.client.force_login(self.admin_user)
        act_res = self.client.post('/myapp/admin_hospitals/', {
            'hospital_id': self.hospital.id,
            'action': 'enable'
        })
        self.assertRedirects(act_res, '/myapp/admin_hospitals/')

        self.hospital.refresh_from_db()
        self.hospital.USER.refresh_from_db()
        self.assertEqual(self.hospital.status, 'active')
        self.assertEqual(self.hospital.USER.status, 'active')

        # 6. Reactivated hospital can now log in
        self.client.logout()
        login_ok = self.client.post('/myapp/login_get/', {
            'username': 'hosp_susp_tester',
            'password': 'Password@123'
        }, follow=True)
        self.assertTrue(login_ok.context['user'].is_authenticated)

    def test_admin_disable_and_enable_donor(self):
        # 1. Admin disables active donor
        self.client.force_login(self.admin_user)
        res = self.client.post('/myapp/admin_donors/', {
            'donor_id': self.donor.id,
            'action': 'disable'
        })
        self.assertRedirects(res, '/myapp/admin_donors/')

        # 2. Donor USER status is disabled and LOGIN is_active is False
        self.donor.refresh_from_db()
        self.donor.USER.refresh_from_db()
        self.donor.LOGIN.refresh_from_db()
        self.assertEqual(self.donor.USER.status, 'disabled')
        self.assertFalse(self.donor.LOGIN.is_active)

        # 3. Disabled donor cannot log in
        self.client.logout()
        login_res = self.client.post('/myapp/login_get/', {
            'username': 'donor_dis_tester',
            'password': 'Password@123'
        }, follow=True)
        self.assertContains(login_res, 'disabled')
        self.assertFalse(login_res.context['user'].is_authenticated)

        # 4. If an active session accesses donor_home, it is kicked out
        self.client.force_login(self.d_user)
        home_res = self.client.get('/myapp/donor_home/', follow=True)
        self.assertContains(home_res, 'disabled')
        self.assertFalse(home_res.context['user'].is_authenticated)

        # 5. Disabled donor cannot accept blood request
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hospital, blood_group='O+', units_required='1 Unit',
            location='Kozhikode', description='Test request', request_status='APPROVED',
            emergency='no', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        self.client.force_login(self.d_user)
        accept_res = self.client.post('/myapp/donor_home/', {
            'action': 'accept_request',
            'request_id': req.id
        }, follow=True)
        self.assertContains(accept_res, 'disabled')
        self.assertFalse(donor_response_table.objects.filter(BLOOD_REQUEST=req, DONOR=self.donor).exists())

        # 6. Admin enables the donor
        self.client.force_login(self.admin_user)
        enable_res = self.client.post('/myapp/admin_donors/', {
            'donor_id': self.donor.id,
            'action': 'enable'
        })
        self.assertRedirects(enable_res, '/myapp/admin_donors/')

        self.donor.refresh_from_db()
        self.donor.USER.refresh_from_db()
        self.donor.LOGIN.refresh_from_db()
        self.assertEqual(self.donor.USER.status, 'active')
        self.assertTrue(self.donor.LOGIN.is_active)

        # 7. Enabled donor can log in
        self.client.logout()
        login_ok = self.client.post('/myapp/login_get/', {
            'username': 'donor_dis_tester',
            'password': 'Password@123'
        }, follow=True)
        self.assertTrue(login_ok.context['user'].is_authenticated)

    def test_admin_portal_views_contain_suspension_and_disable_elements(self):
        self.client.force_login(self.admin_user)
        # Check admin hospitals view
        hosp_res = self.client.get('/myapp/admin_hospitals/?status=all')
        self.assertEqual(hosp_res.status_code, 200)
        self.assertContains(hosp_res, 'Disabled')
        self.assertContains(hosp_res, 'bi-slash-circle')
        self.assertContains(hosp_res, 'editHospitalModal')

        # Check admin donors view
        donor_res = self.client.get('/myapp/admin_donors/')
        self.assertEqual(donor_res.status_code, 200)
        self.assertContains(donor_res, 'ACCOUNT STATUS')
        self.assertContains(donor_res, 'bi-slash-circle')
        self.assertContains(donor_res, 'editDonorModal')

    def test_admin_toggle_status_hospital_like_bloodbank(self):
        self.client.force_login(self.admin_user)
        # 1. Toggle status from active to suspended
        res = self.client.post('/myapp/admin_hospitals/', {
            'hospital_id': self.hospital.id,
            'action': 'toggle_status'
        })
        self.assertRedirects(res, '/myapp/admin_hospitals/')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, 'suspended')
        self.assertEqual(self.hospital.USER.status, 'suspended')
        self.assertFalse(self.hospital.LOGIN.is_active)

        # 2. Toggle status from suspended back to active
        res2 = self.client.post('/myapp/admin_hospitals/', {
            'hospital_id': self.hospital.id,
            'action': 'toggle_status'
        })
        self.assertRedirects(res2, '/myapp/admin_hospitals/')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, 'active')
        self.assertEqual(self.hospital.USER.status, 'active')
        self.assertTrue(self.hospital.LOGIN.is_active)

    def test_admin_toggle_status_donor_like_bloodbank(self):
        self.client.force_login(self.admin_user)
        # 1. Toggle status from active to suspended
        res = self.client.post('/myapp/admin_donors/', {
            'donor_id': self.donor.id,
            'action': 'toggle_status'
        })
        self.assertRedirects(res, '/myapp/admin_donors/')
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.USER.status, 'disabled')
        self.assertFalse(self.donor.LOGIN.is_active)

        # 2. Toggle status from suspended back to active
        res2 = self.client.post('/myapp/admin_donors/', {
            'donor_id': self.donor.id,
            'action': 'toggle_status'
        })
        self.assertRedirects(res2, '/myapp/admin_donors/')
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.USER.status, 'active')
        self.assertTrue(self.donor.LOGIN.is_active)

    def test_admin_edit_modal_status_update_for_hospital_and_donor(self):
        self.client.force_login(self.admin_user)
        # Update hospital via edit modal dropdown (action=reject -> suspend)
        res_h = self.client.post('/myapp/admin_hospitals/', {
            'hospital_id': self.hospital.id,
            'action': 'reject'
        })
        self.assertRedirects(res_h, '/myapp/admin_hospitals/')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, 'rejected')

        # Approve hospital via modal
        res_h_appr = self.client.post('/myapp/admin_hospitals/', {
            'hospital_id': self.hospital.id,
            'action': 'approve'
        })
        self.assertRedirects(res_h_appr, '/myapp/admin_hospitals/')
        self.hospital.refresh_from_db()
        self.assertEqual(self.hospital.status, 'active')

        # Update donor via edit modal dropdown (action=reject -> disable)
        res_d = self.client.post('/myapp/admin_donors/', {
            'donor_id': self.donor.id,
            'action': 'reject'
        })
        self.assertRedirects(res_d, '/myapp/admin_donors/')
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.USER.status, 'disabled')

        # Approve donor via modal
        res_d_appr = self.client.post('/myapp/admin_donors/', {
            'donor_id': self.donor.id,
            'action': 'approve'
        })
        self.assertRedirects(res_d_appr, '/myapp/admin_donors/')
        self.donor.refresh_from_db()
        self.assertEqual(self.donor.USER.status, 'active')
        self.assertTrue(self.donor.LOGIN.is_active)


class TransfusionDeferralAndEligibilityTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Admin
        self.admin_login = User.objects.create_superuser('admin_tx', 'admin_tx@test.com', 'AdminPass@123')
        self.admin_user = user_table.objects.create(LOGIN=self.admin_login, name='Admin TX', email='admin_tx@test.com', phone='9000000001', role='admin', status='active', created_at=datetime.date.today())

        # Hospital
        self.hosp_login = User.objects.create_user('hosp_tx', 'hosp_tx@test.com', 'Pass@123')
        self.hosp_user = user_table.objects.create(LOGIN=self.hosp_login, name='City Hospital', email='hosp_tx@test.com', phone=9000000002, role='hospital', status='active', created_at=datetime.date.today())
        self.hosp = hospitl_table.objects.create(
            LOGIN=self.hosp_login, USER=self.hosp_user, hospital_name='City Hospital',
            license_number='LIC-HOSP-1', address='Kozhikode, Kerala', contact_person='Dr. Head',
            phone=9000000002, email='hosp_tx@test.com', status='active'
        )

        # Patient 1 (transfusion recipient)
        self.pat_login = User.objects.create_user('pat_recip', 'pat_recip@test.com', 'Pass@123')
        group_pat, _ = Group.objects.get_or_create(name='patient')
        self.pat_login.groups.add(group_pat)
        self.pat_user = user_table.objects.create(LOGIN=self.pat_login, name='Recipient Patient', email='pat_recip@test.com', phone=9000000003, role='patient', status='active', created_at=datetime.date.today())
        self.patient = patient_table.objects.create(
            LOGIN=self.pat_login, USER=self.pat_user, blood_group='B+',
            dob=datetime.date(1995, 5, 10), address='Kozhikode, Kerala',
            name='Recipient Patient'
        )
        self.donor_recip = donor_table.objects.create(
            LOGIN=self.pat_login, USER=self.pat_user, blood_group='B+',
            dob=datetime.date(1995, 5, 10), address='Kozhikode, Kerala',
            eligibility_status='eligible'
        )

        # Other requester (needs blood)
        self.other_login = User.objects.create_user('other_pat', 'other_pat@test.com', 'Pass@123')
        self.other_login.groups.add(group_pat)
        self.other_user = user_table.objects.create(LOGIN=self.other_login, name='Other Patient', email='other_pat@test.com', phone=9000000004, role='patient', status='active', created_at=datetime.date.today())
        self.other_patient = patient_table.objects.create(
            LOGIN=self.other_login, USER=self.other_user, blood_group='B+',
            dob=datetime.date(1992, 1, 1), address='Kozhikode, Kerala',
            name='Other Patient'
        )
        self.req_to_accept = blood_requests_table.objects.create(
            PATIENT=self.other_patient, HOSPITAL=self.hosp, patient_name='Other Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Needs 1 unit B+ blood', location='Kozhikode, Kerala',
            request_status='APPROVED', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )

    def test_recent_transfusion_blocks_accepting_blood_request(self):
        # Create a transfusion record 15 days ago for the recipient patient
        past_tx_date = datetime.date.today() - datetime.timedelta(days=15)
        patient_past_req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Previous request', location='Kozhikode, Kerala',
            request_status='COMPLETED', created_at=past_tx_date.strftime('%Y-%m-%d')
        )
        transfusion_table.objects.create(
            BLOOD_REQUEST=patient_past_req,
            donor_id='D-101',
            blood_bag_id='BAG-999',
            quantity='1 Unit',
            transfusion_date=past_tx_date,
            staff_name='Nurse Sarah',
            clinical_notes='Successful transfusion'
        )

        # Recipient attempts to accept other person's blood request
        self.client.force_login(self.pat_login)
        resp = self.client.post('/myapp/accept_blood_request/', {
            'request_id': self.req_to_accept.id
        }, follow=True)

        self.assertContains(resp, 'Failed to accept request')
        self.assertContains(resp, '90 days')
        self.assertFalse(donor_response_table.objects.filter(BLOOD_REQUEST=self.req_to_accept, DONOR=self.donor_recip).exists())

        # Check donor profile status is updated to ineligible
        self.donor_recip.refresh_from_db()
        self.assertEqual(self.donor_recip.eligibility_status, 'ineligible')

        # Check patient_home renders ineligible reason
        home_resp = self.client.get('/myapp/patient_home/')
        self.assertFalse(home_resp.context['is_eligible'])
        self.assertIn('90 days', home_resp.context['ineligible_reason'])
        self.assertContains(home_resp, 'NOT ELIGIBLE')

    def test_transfusion_over_90_days_ago_allows_accepting_blood_request(self):
        # Create a transfusion record 95 days ago
        old_tx_date = datetime.date.today() - datetime.timedelta(days=95)
        patient_past_req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Old request', location='Kozhikode, Kerala',
            request_status='COMPLETED', created_at=old_tx_date.strftime('%Y-%m-%d')
        )
        transfusion_table.objects.create(
            BLOOD_REQUEST=patient_past_req,
            donor_id='D-102',
            blood_bag_id='BAG-100',
            quantity='1 Unit',
            transfusion_date=old_tx_date,
            staff_name='Nurse John',
            clinical_notes='Completed over 90 days ago'
        )

        self.donor_recip.eligibility_status = 'eligible'
        self.donor_recip.save()

        # Recipient attempts to accept request
        self.client.force_login(self.pat_login)
        resp = self.client.post('/myapp/accept_blood_request/', {
            'request_id': self.req_to_accept.id
        }, follow=True)

        self.assertTrue(donor_response_table.objects.filter(BLOOD_REQUEST=self.req_to_accept, DONOR=self.donor_recip).exists())
        self.assertContains(resp, 'Request accepted!')

    def test_sync_transfusion_deferrals_in_db_updates_accounts(self):
        from myapp.views import sync_transfusion_deferrals_in_db

        # Patient had a transfusion 20 days ago, but donor is marked 'eligible'
        tx_date = datetime.date.today() - datetime.timedelta(days=20)
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Request with tx', location='Kozhikode',
            request_status='COMPLETED', created_at=tx_date.strftime('%Y-%m-%d')
        )
        transfusion_table.objects.create(
            BLOOD_REQUEST=req, donor_id='D-105', blood_bag_id='BAG-505',
            quantity='1 Unit', transfusion_date=tx_date, staff_name='Dr. Rao',
            clinical_notes='Transfused'
        )

        self.donor_recip.eligibility_status = 'eligible'
        self.donor_recip.save()

        # Run sync
        updated_count = sync_transfusion_deferrals_in_db()
        self.assertGreaterEqual(updated_count, 1)

        self.donor_recip.refresh_from_db()
        self.assertEqual(self.donor_recip.eligibility_status, 'ineligible')

    def test_hospital_save_transfusion_marks_recipient_donor_ineligible(self):
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Hospital transfusion test', location='Kozhikode',
            request_status='APPROVED', created_at=datetime.date.today().strftime('%Y-%m-%d')
        )
        self.donor_recip.eligibility_status = 'eligible'
        self.donor_recip.save()

        self.client.force_login(self.hosp_login)
        resp = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': req.id,
            'source_type': 'donor',
            'donor_id': 'DONOR-TEST',
            'blood_bag_id': 'BAG-AUTO-1',
            'quantity': '1 Unit',
            'transfusion_date': datetime.date.today().strftime('%Y-%m-%d'),
            'staff_name': 'Head Nurse',
            'clinical_notes': 'All vital signs normal'
        })
        self.assertRedirects(resp, '/myapp/hospital_dashboard/')

        self.donor_recip.refresh_from_db()
        self.assertEqual(self.donor_recip.eligibility_status, 'ineligible')

    def test_patient_without_blood_received_is_eligible(self):
        # Patient with no requests or only pending requests has not received blood
        from myapp.views import get_user_transfusion_deferral
        has_tx, tx_date, next_date, days_rem = get_user_transfusion_deferral(self.pat_login)
        self.assertFalse(has_tx)

        # Checking patient_home renders as eligible
        self.client.force_login(self.pat_login)
        home_resp = self.client.get('/myapp/patient_home/')
        self.assertTrue(home_resp.context['is_eligible'])
        self.assertContains(home_resp, 'ELIGIBLE')

    def test_patient_got_blood_from_donor_ineligible_for_90_days(self):
        from myapp.views import get_user_transfusion_deferral
        tx_date = datetime.date.today() - datetime.timedelta(days=10)
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Donor test', location='Kozhikode',
            request_status='APPROVED', created_at=tx_date.strftime('%Y-%m-%d')
        )
        # Donor donated blood
        donor_response_table.objects.create(
            BLOOD_REQUEST=req,
            DONOR=self.donor_recip,
            response_status='DONATED',
            response_time=tx_date.strftime('%Y-%m-%d 10:00:00')
        )

        has_tx, latest_date, next_date, days_rem = get_user_transfusion_deferral(self.pat_login)
        self.assertTrue(has_tx)
        self.assertEqual(latest_date, tx_date)
        self.assertEqual(days_rem, 80)
        self.assertEqual(next_date, tx_date + datetime.timedelta(days=90))

        # Check patient_home
        self.client.force_login(self.pat_login)
        home_resp = self.client.get('/myapp/patient_home/')
        self.assertFalse(home_resp.context['is_eligible'])
        self.assertContains(home_resp, 'NOT ELIGIBLE')

    def test_patient_got_blood_from_blood_bank_ineligible_for_90_days(self):
        from myapp.views import get_user_transfusion_deferral
        tx_date = datetime.date.today() - datetime.timedelta(days=30)
        bb_user = User.objects.create_user('bb_tx_user', 'bb_tx@test.com', 'Pass@123')
        bb_inst = blood_banks_table.objects.create(
            LOGIN=bb_user, blood_bank_name='Test Blood Bank',
            license_number='LIC-BB-1', address='Kozhikode', contact_person='Officer',
            phone=9123456780, email='bb_tx@test.com', status='active'
        )
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='BB test', location='Kozhikode',
            request_status='APPROVED', created_at=tx_date.strftime('%Y-%m-%d'),
            required_date=tx_date
        )
        # Blood bank allocated blood that was USED
        alloc = blood_allocation_table.objects.create(
            BLOOD_REQUEST=req,
            BLOOD_BANK=bb_inst,
            blood_group='B+',
            units_allocated=1,
            status='USED',
            notes='Blood confirmed used'
        )
        from django.utils import timezone
        blood_allocation_table.objects.filter(id=alloc.id).update(allocated_at=timezone.now() - datetime.timedelta(days=30))

        has_tx, latest_date, next_date, days_rem = get_user_transfusion_deferral(self.pat_login)
        self.assertTrue(has_tx)
        self.assertEqual(days_rem, 60)

    def test_patient_got_blood_from_hospital_completed_ineligible_for_90_days(self):
        from myapp.views import get_user_transfusion_deferral
        tx_date = datetime.date.today() - datetime.timedelta(days=45)
        # Hospital completed and fulfilled blood request
        req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Hospital completed test', location='Kozhikode',
            request_status='COMPLETED', required_date=tx_date, created_at=tx_date.strftime('%Y-%m-%d')
        )

        has_tx, latest_date, next_date, days_rem = get_user_transfusion_deferral(self.pat_login)
        self.assertTrue(has_tx)
        self.assertEqual(latest_date, tx_date)
        self.assertEqual(days_rem, 45)

        # After 90 days, becomes eligible
        old_date = datetime.date.today() - datetime.timedelta(days=91)
        req.required_date = old_date
        req.save()
        has_tx_after, _, _, _ = get_user_transfusion_deferral(self.pat_login)
        self.assertFalse(has_tx_after)

    def test_donated_today_makes_user_ineligible_for_90_days_and_blocks_accepting_request(self):
        from myapp.views import get_user_eligibility
        # Set donor's last donation date to today
        today = datetime.date.today()
        self.donor_recip.last_donation_date = today
        self.donor_recip.eligibility_status = 'eligible'
        self.donor_recip.save()

        # Check eligibility evaluator
        is_eligible, reason, next_elig_dt, days_rem = get_user_eligibility(self.pat_login)
        self.assertFalse(is_eligible)
        self.assertIn('donated blood', reason.lower())
        self.assertEqual(days_rem, 90)
        self.assertEqual(next_elig_dt, today + datetime.timedelta(days=90))

        # Attempt to accept blood request while ineligible
        self.client.force_login(self.pat_login)
        resp = self.client.post('/myapp/accept_blood_request/', {
            'request_id': self.req_to_accept.id
        }, follow=True)

        self.assertContains(resp, 'Failed to accept request')
        self.assertContains(resp, '90 days')
        self.assertFalse(donor_response_table.objects.filter(BLOOD_REQUEST=self.req_to_accept, DONOR=self.donor_recip).exists())

        # When 90-day cooldown expires (donated 91 days ago)
        self.donor_recip.last_donation_date = today - datetime.timedelta(days=91)
        self.donor_recip.save()
        is_eligible_after, _, _, _ = get_user_eligibility(self.pat_login)
        self.assertTrue(is_eligible_after)

        # Now can accept blood request
        resp2 = self.client.post('/myapp/accept_blood_request/', {
            'request_id': self.req_to_accept.id
        }, follow=True)
        self.assertTrue(donor_response_table.objects.filter(BLOOD_REQUEST=self.req_to_accept, DONOR=self.donor_recip, response_status='ACCEPTED').exists())

    def test_completed_blood_request_on_date_x_makes_user_ineligible_for_90_days(self):
        from myapp.views import get_user_eligibility
        # Create a blood request that is marked COMPLETED on date X (10 days ago)
        date_x = datetime.date.today() - datetime.timedelta(days=10)
        req_x = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Request completed on date X', location='Kozhikode',
            request_status='COMPLETED', required_date=date_x, created_at=date_x.strftime('%Y-%m-%d')
        )

        is_eligible, reason, next_elig_dt, days_rem = get_user_eligibility(self.pat_login)
        self.assertFalse(is_eligible)
        self.assertIn('request was completed', reason.lower())
        self.assertEqual(days_rem, 80)
        self.assertEqual(next_elig_dt, date_x + datetime.timedelta(days=90))

        # Attempting to accept blood request must fail
        self.client.force_login(self.pat_login)
        resp = self.client.post('/myapp/accept_blood_request/', {
            'request_id': self.req_to_accept.id
        }, follow=True)
        self.assertContains(resp, 'Failed to accept request')
        self.assertContains(resp, '90 days')
        self.assertFalse(donor_response_table.objects.filter(BLOOD_REQUEST=self.req_to_accept, DONOR=self.donor_recip).exists())

        # When 90 days have passed since date X (e.g. date X was 95 days ago)
        old_x = datetime.date.today() - datetime.timedelta(days=95)
        req_x.required_date = old_x
        req_x.save()

        is_eligible_after, _, _, _ = get_user_eligibility(self.pat_login)
        self.assertTrue(is_eligible_after)

    def test_pending_request_does_not_trigger_90_day_medical_cooldown(self):
        from myapp.views import get_user_eligibility
        # Create an APPROVED/PENDING request (not completed)
        active_req = blood_requests_table.objects.create(
            PATIENT=self.patient, HOSPITAL=self.hosp, patient_name='Recipient Patient',
            blood_group='B+', units_required='1 Unit', emergency='no',
            description='Active pending request', location='Kozhikode',
            request_status='APPROVED', required_date=datetime.date.today(),
            created_at=datetime.date.today().strftime('%Y-%m-%d')
        )

        # Medically they are not in 90-day cooldown because request is not COMPLETED
        is_eligible, reason, _, _ = get_user_eligibility(self.pat_login)
        self.assertTrue(is_eligible)


class HospitalEmergencyBloodGroupTargetingTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Emergency hospital placeholder user
        self.emerg_user, _ = User.objects.get_or_create(username='hospital_emergency', defaults={'email': 'emerg@test.com'})
        p_grp, _ = Group.objects.get_or_create(name='patient')
        self.emerg_user.groups.add(p_grp)
        self.emerg_u_tab, _ = user_table.objects.get_or_create(
            LOGIN=self.emerg_user,
            defaults={'name': 'Emerg Placeholder', 'email': 'emerg@test.com', 'phone': 0, 'role': 'patient', 'status': 'active', 'created_at': datetime.date.today()}
        )
        self.emerg_patient, _ = patient_table.objects.get_or_create(
            LOGIN=self.emerg_user,
            defaults={'USER': self.emerg_u_tab, 'name': 'Emerg Placeholder', 'dob': datetime.date(1990, 1, 1), 'blood_group': 'O+', 'address': 'Kozhikode'}
        )

        # Hospital
        self.hosp_user = User.objects.create_user(username='hosp_emerg_user', password='Password@123')
        h_grp, _ = Group.objects.get_or_create(name='hospital')
        self.hosp_user.groups.add(h_grp)
        self.hosp_u_tab = user_table.objects.create(
            LOGIN=self.hosp_user, name='Government Medical College', email='gmc@test.com', phone=9876543299, role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hosp = hospitl_table.objects.create(
            LOGIN=self.hosp_user, USER=self.hosp_u_tab, hospital_name='Government Medical College, Kozhikode',
            license_number='GMC-123', address='Kozhikode', contact_person='Dr. Rao', phone=9876543299, email='gmc@test.com', status='active', has_blood_bank='no'
        )

        # A+ Donor
        self.donor_a_user = User.objects.create_user(username='donor_a_pos', password='Password@123')
        d_grp, _ = Group.objects.get_or_create(name='donor')
        self.donor_a_user.groups.add(d_grp)
        self.donor_a_tab = user_table.objects.create(
            LOGIN=self.donor_a_user, name='Donor A Pos', email='donor_a@test.com', phone=9876543201, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor_a = donor_table.objects.create(
            LOGIN=self.donor_a_user, USER=self.donor_a_tab, dob=datetime.date(1995, 1, 1), blood_group='A+', address='Kozhikode', eligibility_status='eligible'
        )

        # B+ Donor (e.g. Dilnath)
        self.donor_b_user = User.objects.create_user(username='dilnath_donor', password='Password@123')
        self.donor_b_user.groups.add(d_grp)
        self.donor_b_tab = user_table.objects.create(
            LOGIN=self.donor_b_user, name='Dilnath', email='dilnath@test.com', phone=9876543202, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor_b = donor_table.objects.create(
            LOGIN=self.donor_b_user, USER=self.donor_b_tab, dob=datetime.date(1996, 2, 2), blood_group='B+', address='Kozhikode', eligibility_status='eligible'
        )

        # Create active emergency blood request for A+ blood
        self.emergency_req = blood_requests_table.objects.create(
            PATIENT=self.emerg_patient,
            HOSPITAL=self.hosp,
            blood_group='A+',
            units_required='2',
            emergency='yes',
            request_status='APPROVED',
            location='Kozhikode',
            description='Emergency trauma blood needed',
            patient_name='Critical Patient',
            required_date=datetime.date.today() + datetime.timedelta(days=1),
            created_at=datetime.date.today().strftime('%Y-%m-%d')
        )

    def test_emergency_request_shown_only_to_accounts_with_matching_blood_group(self):
        # 1. B+ Donor visits donor_home: Should NOT see the A+ emergency request banner or notification
        self.client.force_login(self.donor_b_user)
        resp_b = self.client.get('/myapp/donor_home/')
        self.assertIsNone(resp_b.context['latest_emergency'])
        self.assertNotContains(resp_b, '🚨 Hospital Emergency Blood Request Active')
        emerg_notifs_b = [n for n in resp_b.context['notifications'] if n.get('is_emergency')]
        self.assertEqual(len(emerg_notifs_b), 0)

        # 2. A+ Donor visits donor_home: SHOULD see the A+ emergency request banner and notification
        self.client.force_login(self.donor_a_user)
        resp_a = self.client.get('/myapp/donor_home/')
        self.assertIsNotNone(resp_a.context['latest_emergency'])
        self.assertEqual(resp_a.context['latest_emergency'].id, self.emergency_req.id)
        self.assertContains(resp_a, '🚨 Hospital Emergency Blood Request Active')
        self.assertContains(resp_a, 'Government Medical College, Kozhikode')
        emerg_notifs_a = [n for n in resp_a.context['notifications'] if n.get('is_emergency')]
        self.assertEqual(len(emerg_notifs_a), 1)
        self.assertEqual(emerg_notifs_a[0]['title'], '🚨 Hospital Emergency Request')

    def test_emergency_request_shown_only_to_patients_with_matching_blood_group(self):
        # Create B+ patient and A+ patient
        p_grp = Group.objects.get(name='patient')

        pat_b_user = User.objects.create_user(username='pat_b_pos', password='Password@123')
        pat_b_user.groups.add(p_grp)
        pat_b_tab = user_table.objects.create(
            LOGIN=pat_b_user, name='Patient B', email='pat_b@test.com', phone=9876543203, role='patient', status='active', created_at=datetime.date.today()
        )
        patient_table.objects.create(
            LOGIN=pat_b_user, USER=pat_b_tab, name='Patient B', dob=datetime.date(1992, 3, 3), blood_group='B+', address='Kozhikode'
        )

        pat_a_user = User.objects.create_user(username='pat_a_pos', password='Password@123')
        pat_a_user.groups.add(p_grp)
        pat_a_tab = user_table.objects.create(
            LOGIN=pat_a_user, name='Patient A', email='pat_a@test.com', phone=9876543204, role='patient', status='active', created_at=datetime.date.today()
        )
        patient_table.objects.create(
            LOGIN=pat_a_user, USER=pat_a_tab, name='Patient A', dob=datetime.date(1993, 4, 4), blood_group='A+', address='Kozhikode'
        )

        # 1. B+ Patient visits patient_home: Should NOT see the A+ emergency request banner or notification
        self.client.force_login(pat_b_user)
        resp_b = self.client.get('/myapp/patient_home/')
        self.assertIsNone(resp_b.context['latest_emergency'])
        self.assertNotContains(resp_b, '🚨 Hospital Emergency Blood Request Active')
        emerg_notifs_b = [n for n in resp_b.context['notifications'] if n.get('is_emergency')]
        self.assertEqual(len(emerg_notifs_b), 0)

        # 2. A+ Patient visits patient_home: SHOULD see the A+ emergency request banner and notification
        self.client.force_login(pat_a_user)
        resp_a = self.client.get('/myapp/patient_home/')
        self.assertIsNotNone(resp_a.context['latest_emergency'])
        self.assertEqual(resp_a.context['latest_emergency'].id, self.emergency_req.id)
        self.assertContains(resp_a, '🚨 Hospital Emergency Blood Request Active')

class HospitalWithBloodBankSupplyTests(TestCase):
    def setUp(self):
        self.hosp_group, _ = Group.objects.get_or_create(name='hospital')
        self.pat_group, _ = Group.objects.get_or_create(name='patient')

        # Hospital with integrated blood bank
        self.hosp_user = User.objects.create_user(username='hosp_bb_user', password='Password@123')
        self.hosp_user.groups.add(self.hosp_group)
        self.hosp_user_tab = user_table.objects.create(
            LOGIN=self.hosp_user, name='City Hospital & Blood Bank', email='hosp_bb@test.com', phone=9876543201, role='hospital', status='active', created_at=datetime.date.today()
        )
        self.hospital = hospitl_table.objects.create(
            LOGIN=self.hosp_user, USER=self.hosp_user_tab, hospital_name='City Hospital & Blood Bank', license_number='LIC-HOSP-BB-01', phone=9876543201, address='Kozhikode, Kerala', status='active', has_blood_bank='yes'
        )

        # Patient user & profile
        self.pat_user = User.objects.create_user(username='patient_for_bb', password='Password@123')
        self.pat_user.groups.add(self.pat_group)
        self.pat_user_tab = user_table.objects.create(
            LOGIN=self.pat_user, name='John Doe', email='john@test.com', phone=9876543202, role='patient', status='active', created_at=datetime.date.today()
        )
        self.patient = patient_table.objects.create(
            LOGIN=self.pat_user, USER=self.pat_user_tab, name='John Doe', dob=datetime.date(1990, 1, 1), blood_group='B+', address='Kozhikode'
        )

        # Donor user & profile
        self.donor_group, _ = Group.objects.get_or_create(name='donor')
        self.donor_user = User.objects.create_user(username='donor_for_bb', password='Password@123')
        self.donor_user.groups.add(self.donor_group)
        self.donor_user_tab = user_table.objects.create(
            LOGIN=self.donor_user, name='Alice Donor', email='alice@test.com', phone=9876543203, role='donor', status='active', created_at=datetime.date.today()
        )
        self.donor = donor_table.objects.create(
            LOGIN=self.donor_user, USER=self.donor_user_tab, dob=datetime.date(1995, 5, 5), blood_group='B+', address='Kozhikode', eligibility_status='eligible'
        )

        # Approved blood request for this hospital
        self.req = blood_requests_table.objects.create(
            PATIENT=self.patient,
            HOSPITAL=self.hospital,
            blood_group='B+',
            units_required='2 Units',
            location='Kozhikode',
            description='Surgery requirement',
            request_status='APPROVED',
            created_at=datetime.date.today().strftime('%Y-%m-%d'),
            verified_at=datetime.date.today().strftime('%Y-%m-%d'),
            patient_name='John Doe',
            age=35
        )

        from myapp.views import ensure_hospital_blood_bank
        self.bb = ensure_hospital_blood_bank(self.hospital)
        # Give blood bank 5 units of B+
        inv = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        inv.units_available = '5'
        inv.save()

    def test_hospital_dashboard_lists_pending_requests_and_stock_for_hospital_with_blood_bank(self):
        self.client.force_login(self.hosp_user)
        res = self.client.get('/myapp/hospital_dashboard/?tab=inventory')
        self.assertEqual(res.status_code, 200)

        # Verify bb_pending_requests is populated
        bb_reqs = res.context.get('bb_pending_requests')
        self.assertIsNotNone(bb_reqs)
        matching = [r for r in bb_reqs if r.id == self.req.id]
        self.assertEqual(len(matching), 1)
        r = matching[0]
        self.assertEqual(r.blood_group, 'B+')
        self.assertEqual(r.remaining_units, '2')
        self.assertEqual(r.bb_stock, '5')
        self.assertTrue(r.bb_can_supply)

        # HTML should render "Supply Blood" button
        html = res.content.decode('utf-8')
        self.assertIn('Pending Requests Awaiting Blood Bank Supply', html)
        self.assertIn('Supply Blood', html)
        self.assertIn(f'value="{self.req.id}"', html)

    def test_hospital_with_blood_bank_supplies_blood(self):
        self.client.force_login(self.hosp_user)
        # Submit fulfill_request
        res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'fulfill_request',
            'request_id': self.req.id,
            'redirect_tab': 'inventory'
        })
        self.assertRedirects(res, '/myapp/hospital_dashboard/?tab=inventory')

        # 1. Inventory deducted by 2 units (5 - 2 = 3)
        inv = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        self.assertEqual(inv.units_available, '3')

        # 2. Allocation created with RESERVED status
        alloc = blood_allocation_table.objects.filter(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bb).first()
        self.assertIsNotNone(alloc)
        self.assertEqual(alloc.units_allocated, 2)
        self.assertEqual(alloc.status, 'RESERVED')

        # 3. Request status updated to DISPATCHED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'DISPATCHED')

        # 4. Draft transfusion records created
        txs = transfusion_table.objects.filter(BLOOD_REQUEST=self.req)
        self.assertEqual(txs.count(), 2)
        for tx in txs:
            self.assertTrue(tx.donor_id.startswith('BB-'))
            self.assertTrue(tx.blood_bag_id.startswith(f"BB-BAG-{self.req.id:04d}"))
            self.assertEqual(tx.quantity, '1 Unit')

        # 5. Dashboard inventory tab now lists active dispatch with Return to Inventory button
        res2 = self.client.get('/myapp/hospital_dashboard/?tab=inventory')
        active_allocs = res2.context.get('bb_active_allocations')
        self.assertEqual(len(active_allocs), 1)
        self.assertEqual(active_allocs[0].id, alloc.id)
        html = res2.content.decode('utf-8')
        self.assertIn('Return to Inventory', html)

    def test_hospital_with_blood_bank_returns_unused_blood(self):
        self.client.force_login(self.hosp_user)
        # First supply
        self.client.post('/myapp/hospital_dashboard/', {
            'action': 'fulfill_request',
            'request_id': self.req.id,
            'redirect_tab': 'inventory'
        })
        alloc = blood_allocation_table.objects.get(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bb)

        # Now return blood
        res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'return_unused_blood',
            'allocation_id': alloc.id,
            'redirect_tab': 'inventory'
        })
        self.assertRedirects(res, '/myapp/hospital_dashboard/?tab=inventory')

        # 1. Units restored to 5
        inv = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        self.assertEqual(inv.units_available, '5')

        # 2. Allocation marked RETURNED
        alloc.refresh_from_db()
        self.assertEqual(alloc.status, 'RETURNED')

        # 3. Request status reopened to APPROVED
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'APPROVED')

        # 4. Draft transfusion records removed
        self.assertEqual(transfusion_table.objects.filter(BLOOD_REQUEST=self.req).count(), 0)

    def test_partial_supply_and_insufficient_stock(self):
        self.client.force_login(self.hosp_user)
        # Set stock to 1 unit only (less than the 2 units needed)
        inv = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        inv.units_available = '1'
        inv.save()

        # Supply
        res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'fulfill_request',
            'request_id': self.req.id,
            'redirect_tab': 'inventory'
        })
        self.assertRedirects(res, '/myapp/hospital_dashboard/?tab=inventory')

        # Stock is now 0
        inv.refresh_from_db()
        self.assertEqual(inv.units_available, '0')

        # Allocation has 1 unit
        alloc = blood_allocation_table.objects.get(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bb)
        self.assertEqual(alloc.units_allocated, 1)

        # Now try to supply again with 0 units available -> should fail with error
        res_fail = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'fulfill_request',
            'request_id': self.req.id,
            'redirect_tab': 'inventory'
        })
        self.assertRedirects(res_fail, '/myapp/hospital_dashboard/?tab=inventory')
        # Check error message in session
        messages = list(res_fail.wsgi_request._messages)
        self.assertTrue(any('Insufficient stock' in str(m) for m in messages))

    def test_regular_hospital_without_blood_bank_has_no_supply_blood(self):
        # Hospital without blood bank
        h_user2 = User.objects.create_user(username='hosp_regular_user', password='Password@123')
        h_user2.groups.add(self.hosp_group)
        h_user_tab2 = user_table.objects.create(
            LOGIN=h_user2, name='General Hospital', email='hosp_reg@test.com', phone=9876543209, role='hospital', status='active', created_at=datetime.date.today()
        )
        hosp2 = hospitl_table.objects.create(
            LOGIN=h_user2, USER=h_user_tab2, hospital_name='General Hospital', license_number='LIC-HOSP-REG', phone=9876543209, address='Kozhikode, Kerala', status='active', has_blood_bank='no'
        )

        self.client.force_login(h_user2)
        res = self.client.get('/myapp/hospital_dashboard/')
        self.assertIsNone(res.context.get('bb_profile'))
        self.assertEqual(len(res.context.get('bb_pending_requests', [])), 0)
        self.assertEqual(len(res.context.get('bb_active_allocations', [])), 0)
        html = res.content.decode('utf-8')
        self.assertNotIn('Pending Requests Awaiting Blood Bank Supply', html)

    def test_hospital_appointments_tab_renders_donation_details_table_and_modal(self):
        self.client.force_login(self.hosp_user)
        res = self.client.get('/myapp/hospital_dashboard/?tab=appointments')
        self.assertEqual(res.status_code, 200)

        # Context checks
        self.assertIn('bb_donations', res.context)
        self.assertIn('total_bb_donated_units_fmt', res.context)
        self.assertIn('all_donors', res.context)

        html = res.content.decode('utf-8')
        # Check UI components
        self.assertIn('Appointments & Donations', html)
        self.assertIn('Blood Inventory Donation Details', html)
        self.assertIn('hospital-bb-donations-table', html)
        self.assertIn('recordHospitalBBDonationModal', html)
        self.assertIn('Record Walk-In Donation', html)

    def test_marking_appointment_donated_records_donation_in_bb_donations_and_updates_inventory(self):
        self.client.force_login(self.hosp_user)

        # Create an approved appointment
        appt = appointment_table.objects.create(
            USER=self.donor_user_tab,
            BLOOD_BANK=self.bb,
            appointment_date=datetime.date.today(),
            time_slot='10:00 AM',
            purpose='Voluntary Blood Donation',
            status='APPROVED'
        )

        # Initial stock of B+ is 5
        inv_before = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        self.assertEqual(inv_before.units_available, '5')

        # Mark appointment donated (350 ml = 1 Unit)
        res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'mark_appointment_donated',
            'appointment_id': appt.id,
            'units_donated': '350',
            'unit_type': 'ml',
            'redirect_tab': 'appointments'
        })
        self.assertRedirects(res, '/myapp/hospital_dashboard/?tab=appointments')

        # 1. Appointment status updated to COMPLETED
        appt.refresh_from_db()
        self.assertEqual(appt.status, 'COMPLETED')

        # 2. Donation history record created
        don_rec = donation_history_table.objects.filter(BLOOD_BANK=self.bb, DONOR=self.donor).first()
        self.assertIsNotNone(don_rec)
        self.assertEqual(don_rec.donation_type, 'Appointment Donation')
        self.assertEqual(don_rec.blood_group, 'B+')

        # 3. Inventory stock incremented from 5 to 6
        inv_after = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        self.assertEqual(inv_after.units_available, '6')

        # 4. View dashboard appointments tab: donation is listed under appointment details
        dash_res = self.client.get('/myapp/hospital_dashboard/?tab=appointments')
        bb_donations = dash_res.context.get('bb_donations')
        self.assertEqual(len(bb_donations), 1)
        self.assertEqual(bb_donations[0].id, don_rec.id)
        self.assertEqual(bb_donations[0].display_units, '1 Unit')

        html = dash_res.content.decode('utf-8')
        self.assertIn('Alice Donor', html)
        self.assertIn('Stock Credited', html)
        self.assertIn('Appointment Donation', html)
        self.assertIn(f'#DON-{don_rec.id:04d}', html)

    def test_recording_walk_in_bb_donation_adds_to_inventory_and_bb_donations(self):
        self.client.force_login(self.hosp_user)

        # Record walk-in donation for A+ (1 Unit)
        res = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'record_bb_donation',
            'donor_id': self.donor.id,
            'blood_group': 'A+',
            'units_donated': '1',
            'unit_type': 'unit',
            'redirect_tab': 'appointments'
        })
        self.assertRedirects(res, '/myapp/hospital_dashboard/?tab=appointments')

        # 1. Donation history record created
        don_rec = donation_history_table.objects.filter(BLOOD_BANK=self.bb, DONOR=self.donor, blood_group='A+').first()
        self.assertIsNotNone(don_rec)
        self.assertEqual(don_rec.donation_type, 'Voluntary Walk-in')

        # 2. Inventory stock for A+ created/updated to 1
        inv = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='A+')
        self.assertEqual(inv.units_available, '1')

        # 3. Rendered in dashboard under appointment details
        dash_res = self.client.get('/myapp/hospital_dashboard/?tab=appointments')
        bb_donations = dash_res.context.get('bb_donations')
        self.assertTrue(any(d.id == don_rec.id for d in bb_donations))

        html = dash_res.content.decode('utf-8')
        self.assertIn('Voluntary Walk-In', html)
        self.assertIn('Stock Credited', html)

    def test_supply_blood_deducts_inventory_and_fulfillment_creates_bb_supply_donation_record(self):
        self.client.force_login(self.hosp_user)

        # 1. Supply blood from hospital's blood bank inventory (needs 2 units of B+, stock starts at 5)
        res_supply = self.client.post('/myapp/hospital_dashboard/', {
            'action': 'fulfill_request',
            'request_id': self.req.id,
            'redirect_tab': 'inventory'
        })
        self.assertRedirects(res_supply, '/myapp/hospital_dashboard/?tab=inventory')

        # Verify inventory was deducted from 5 to 3 immediately
        inv = blood_inventory_table.objects.get(BLOOD_BANK=self.bb, blood_group='B+')
        self.assertEqual(inv.units_available, '3')

        # Allocation is RESERVED and request is DISPATCHED
        alloc = blood_allocation_table.objects.get(BLOOD_REQUEST=self.req, BLOOD_BANK=self.bb)
        self.assertEqual(alloc.status, 'RESERVED')
        self.assertEqual(alloc.units_allocated, 2)
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'DISPATCHED')

        # At this point, fulfillment has NOT occurred yet, so no 'Blood Bank Supply' donation record exists
        supply_don = donation_history_table.objects.filter(
            BLOOD_REQUEST=self.req,
            BLOOD_BANK=self.bb,
            donation_type='Blood Bank Supply'
        ).first()
        self.assertIsNone(supply_don)

        # 2. Respective hospital marks the request as fulfilled / completed
        res_complete = self.client.post('/myapp/complete_blood_request/', {
            'request_id': self.req.id
        })
        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'COMPLETED')

        # 3. Supply blood donation record is added to donation_history_table
        supply_don = donation_history_table.objects.filter(
            BLOOD_REQUEST=self.req,
            BLOOD_BANK=self.bb,
            donation_type='Blood Bank Supply'
        ).first()
        self.assertIsNotNone(supply_don)
        self.assertEqual(supply_don.blood_group, 'B+')
        self.assertEqual(supply_don.units_donated, '2')
        self.assertEqual(supply_don.display_units, '2 Units')
        self.assertEqual(supply_don.donation_type, 'Blood Bank Supply')
        self.assertEqual(supply_don.BLOOD_BANK, self.bb)
        self.assertEqual(supply_don.HOSPITAL, self.hospital)

        # Allocation status is now USED
        alloc.refresh_from_db()
        self.assertEqual(alloc.status, 'USED')

        # 4. View Blood Inventory Donation Details in hospital dashboard (Tab 9 appointments)
        dash_res = self.client.get('/myapp/hospital_dashboard/?tab=appointments')
        bb_donations = dash_res.context.get('bb_donations')
        self.assertTrue(any(d.id == supply_don.id for d in bb_donations))
        self.assertEqual(dash_res.context.get('total_bb_supplied_units_fmt'), '2')

        html = dash_res.content.decode('utf-8')
        self.assertIn('Blood Inventory Donation Details', html)
        self.assertIn('Blood Bank Supply', html)
        self.assertIn('Supplied &amp; Fulfilled', html)
        self.assertIn('City Hospital &amp; Blood Bank', html)
        self.assertIn(f'#DON-{supply_don.id:04d}', html)

    def test_standalone_blood_bank_supply_deducts_inventory_and_fulfillment_records_in_details(self):
        # Create standalone blood bank
        bb_user = User.objects.create_user(username='central_bb_user', password='Password@123')
        group_bb, _ = Group.objects.get_or_create(name='bloodbank')
        bb_user.groups.add(group_bb)
        u_bb = user_table.objects.create(
            LOGIN=bb_user, name='Central Red Cross Blood Bank', email='crc@test.com', phone=9876543299, role='bloodbank', status='active', created_at=datetime.date.today()
        )
        central_bb = blood_banks_table.objects.create(
            LOGIN=bb_user, blood_bank_name='Central Red Cross Blood Bank', license_number='LIC-CRC-01', phone=9876543299, address='Main City', status='active'
        )
        inv_item = blood_inventory_table.objects.create(
            BLOOD_BANK=central_bb, blood_group='B+', units_available='10', last_updated='2026-10-23'
        )

        # Standalone blood bank supplies blood to self.req (needs 2 units)
        self.client.force_login(bb_user)
        res_supply = self.client.post('/myapp/bloodbank_home/', {
            'action': 'fulfill_request',
            'request_id': self.req.id
        })
        self.assertRedirects(res_supply, '/myapp/bloodbank_home/')

        # 1. Inventory is deduced from 10 to 8
        inv_item.refresh_from_db()
        self.assertEqual(inv_item.units_available, '8')

        # 2. Respective hospital records transfusion and fulfills the request
        self.client.force_login(self.hosp_user)
        res_tx = self.client.post('/myapp/hospital_save_transfusion/', {
            'request_id': self.req.id,
            'donor_id': [f'BB-{central_bb.id:03d}'],
            'blood_bag_id': [f'BB-BAG-{self.req.id:04d}-01'],
            'quantity': ['2 Units'],
            'transfusion_date': [datetime.date.today().strftime('%Y-%m-%d')],
            'staff_name': ['Dr. Surgeon'],
            'clinical_notes': ['Successful transfusion']
        })
        self.assertRedirects(res_tx, '/myapp/hospital_dashboard/')

        self.req.refresh_from_db()
        self.assertEqual(self.req.request_status, 'COMPLETED')

        # 3. Supply blood donation record is added to donation_history_table
        supply_don = donation_history_table.objects.filter(
            BLOOD_REQUEST=self.req,
            BLOOD_BANK=central_bb,
            donation_type='Blood Bank Supply'
        ).first()
        self.assertIsNotNone(supply_don)
        self.assertEqual(supply_don.units_donated, '2')
        self.assertEqual(supply_don.donation_type, 'Blood Bank Supply')

        # 4. Visible in Blood Bank Home tab 4
        self.client.force_login(bb_user)
        bb_res = self.client.get('/myapp/bloodbank_home/')
        self.assertContains(bb_res, 'Central Red Cross Blood Bank')
        self.assertContains(bb_res, 'Blood Bank Supply')

        # 5. Visible in Hospital Blood Inventory Donation Details tab 9
        self.client.force_login(self.hosp_user)
        hosp_res = self.client.get('/myapp/hospital_dashboard/?tab=appointments')
        self.assertContains(hosp_res, 'Central Red Cross Blood Bank')
        self.assertContains(hosp_res, 'Blood Bank Supply')
        self.assertContains(hosp_res, 'Supplied &amp; Fulfilled')
















