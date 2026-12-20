from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from datetime import timedelta

from apps.accounts.models import RoleChoices, UserStatusChoices, PartnerDocumentTypeChoices
from apps.accounts.forms import UserRegistrationForm
from apps.locations.models import State, City, Locality
from apps.properties.models import Property, PropertyType, ListingPurposeChoices, ListingStateChoices
from apps.engagements.models import Enquiry, Lead
from apps.services.models import EmailOTP, OTPPurposeChoices
import django.test.client

# Neutralize store_rendered_templates for Python 3.14 copy compatibility
django.test.client.store_rendered_templates = lambda *args, **kwargs: None

User = get_user_model()

class AuthenticationAndOTPWorkflowsTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.state, _ = State.objects.get_or_create(code='MH', defaults={'name': 'Maharashtra'})
        self.city = City.objects.create(state=self.state, name='Mumbai', slug='mumbai')
        self.locality = Locality.objects.create(name='Andheri West', slug='andheri-west', city=self.city)
        self.prop_type = PropertyType.objects.create(name='Apartment', slug='apartment')

        # Create test users
        self.buyer_user = User.objects.create_user(
            username='buyer@example.com',
            email='buyer@example.com',
            phone='9876543210',
            password='TestPassword123!',
            first_name='John',
            last_name='Buyer',
            role=RoleChoices.BUYER
        )

        self.owner_user = User.objects.create_user(
            username='owner@example.com',
            email='owner@example.com',
            phone='9876543211',
            password='TestPassword123!',
            first_name='Jane',
            last_name='Owner',
            role=RoleChoices.OWNER
        )

        self.property_item = Property.objects.create(
            title='Luxury Sea Facing Apartment',
            slug='luxury-sea-facing-apartment',
            description='Gorgeous 3BHK flat in Andheri West',
            listing_purpose=ListingPurposeChoices.BUY,
            property_type=self.prop_type,
            owner=self.owner_user,
            posted_by_user=self.owner_user,
            price=15000000.0,
            bhk=3,
            carpet_area=1200.0,
            city=self.city,
            locality=self.locality,
            address='123 Marine Drive',
            listing_state=ListingStateChoices.ACTIVE
        )

    def test_registration_otp_workflow(self):
        # 1. Registration POST
        from django.core.files.uploadedfile import SimpleUploadedFile
        doc_file = SimpleUploadedFile("gumasta.pdf", b"%PDF-1.4 test doc", content_type="application/pdf")
        reg_response = self.client.post(reverse('accounts:register'), {
            'first_name': 'Alice',
            'last_name': 'Partner',
            'email': 'alice@example.com',
            'phone': '9123456789',
            'role': RoleChoices.PARTNER,
            'password': 'StrongPassword123!',
            'confirm_password': 'StrongPassword123!',
            'agency_name': 'Alice Realty',
            'business_address': '101 Trade Center',
            'business_state': 'Maharashtra',
            'business_city': 'Mumbai',
            'business_pincode': '400050',
            'declaration_accepted': 'on',
            'doc_category_1': 'GUMASTA',
            'doc_file_1': doc_file
        })
        self.assertRedirects(reg_response, reverse('accounts:verify_otp'))

        # Check Email sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Verify your email address | The Home First", mail.outbox[0].subject)
        self.assertIn("The Home First <", mail.outbox[0].from_email)

        # Retrieve OTP record
        otp_obj, code = EmailOTP.generate_otp('alice@example.com', purpose=OTPPurposeChoices.REGISTER, bypass_cooldown=True)

        # 2. Invalid OTP verification
        invalid_res = self.client.post(reverse('accounts:verify_otp'), {'otp': '000000'})
        self.assertEqual(invalid_res.status_code, 200)
        self.assertFalse(User.objects.filter(email='alice@example.com').exists())

        # 3. Valid OTP verification
        valid_res = self.client.post(reverse('accounts:verify_otp'), {'otp': code})
        self.assertTrue(User.objects.filter(email='alice@example.com').exists())
        alice = User.objects.get(email='alice@example.com')
        self.assertTrue(alice.is_active)
        self.assertTrue(alice.email_verified)

    def test_two_factor_login_otp_workflow(self):
        # Step 1: Login POST with correct credentials
        login_res = self.client.post(reverse('accounts:login'), {
            'email': 'buyer@example.com',
            'password': 'TestPassword123!'
        })
        self.assertRedirects(login_res, reverse('accounts:verify_login_otp'))
        self.assertFalse('_auth_user_id' in self.client.session)

        # Email sent
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Your login verification code | The Home First", mail.outbox[0].subject)

        # Step 2: Verify Login OTP
        otp_obj, code = EmailOTP.generate_otp('buyer@example.com', purpose=OTPPurposeChoices.LOGIN, user=self.buyer_user, bypass_cooldown=True)
        verify_res = self.client.post(reverse('accounts:verify_login_otp'), {'otp': code})
        self.assertRedirects(verify_res, reverse('accounts:buyer_dashboard'))

        # Verify authenticated session established
        self.assertTrue('_auth_user_id' in self.client.session)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.buyer_user.id)

    def test_direct_property_interest_and_owner_notification(self):
        self.client.force_login(self.buyer_user)

        # 1. Directly express interest in property (NO OTP required)
        interest_res = self.client.post(reverse('engagements:send-inquiry', args=[self.property_item.slug]), {
            'message': 'I am highly interested in buying this flat.'
        })
        self.assertRedirects(interest_res, reverse('properties:detail', args=[self.property_item.slug]))

        # Verify Enquiry & Lead created in DB
        self.assertTrue(Enquiry.objects.filter(property=self.property_item, sender_user=self.buyer_user).exists())
        self.assertTrue(Lead.objects.filter(property=self.property_item, lead_user=self.buyer_user).exists())

        # Verify Owner notification email directly dispatched with buyer's email & phone
        self.assertGreaterEqual(len(mail.outbox), 1)
        owner_email = mail.outbox[-1]
        self.assertIn("New property enquiry received | The Home First", owner_email.subject)
        self.assertEqual(owner_email.to, [self.owner_user.email])
        self.assertIn(self.buyer_user.email, owner_email.body)
        self.assertIn(self.buyer_user.phone, owner_email.body)

    def test_expired_and_purpose_mismatch_otp_rejection(self):
        otp_obj, code = EmailOTP.generate_otp('buyer@example.com', purpose=OTPPurposeChoices.LOGIN, bypass_cooldown=True)

        # Test purpose mismatch
        is_valid, msg = otp_obj.verify(code, expected_purpose=OTPPurposeChoices.REGISTER)
        self.assertFalse(is_valid)
        self.assertIn("mismatch", msg.lower())

        # Test expired OTP
        otp_obj.expires_at = timezone.now() - timedelta(minutes=1)
        otp_obj.save()
        is_valid_expired, msg_expired = otp_obj.verify(code, expected_purpose=OTPPurposeChoices.LOGIN)
        self.assertFalse(is_valid_expired)
        self.assertIn("expired", msg_expired.lower())

    def test_property_mismatch_otp_rejection(self):
        other_prop = Property.objects.create(
            title='Another Flat',
            slug='another-flat',
            description='Test flat',
            listing_purpose=ListingPurposeChoices.RENT,
            property_type=self.prop_type,
            owner=self.owner_user,
            posted_by_user=self.owner_user,
            rent=25000.0,
            carpet_area=800.0,
            city=self.city,
            locality=self.locality,
            address='456 Link Road',
            listing_state=ListingStateChoices.ACTIVE
        )

        otp_obj, code = EmailOTP.generate_otp(
            email=self.buyer_user.email,
            purpose=OTPPurposeChoices.PROPERTY_INTEREST,
            property_obj=self.property_item,
            bypass_cooldown=True
        )

        # Attempt to verify using wrong property ID
        is_valid, msg = otp_obj.verify(code, expected_purpose=OTPPurposeChoices.PROPERTY_INTEREST, expected_property_id=other_prop.id)
        self.assertFalse(is_valid)
        self.assertIn("not valid for this property", msg.lower())

    def test_document_assistance_independent_submission_workflow(self):
        from apps.accounts.models import DocumentsPendingLead
        from apps.core.models import CompanyNotificationLog
        from apps.services.models import EmailOTP, OTPPurposeChoices

        applicant_email = "partner.applicant@gmail.com"
        applicant_name = "Rajesh Verma"

        # Request & Verify OTP
        self.client.post(reverse('accounts:documents_assistance_send_otp'), {
            'email': applicant_email,
            'name': applicant_name
        })
        otp_obj, code = EmailOTP.generate_otp(applicant_email, purpose=OTPPurposeChoices.DOCUMENT_ASSISTANCE, bypass_cooldown=True)
        self.client.post(reverse('accounts:documents_assistance_verify_otp'), {
            'email': applicant_email,
            'otp': code
        })

        # Independent submission directly succeeds with verified OTP
        success_post = self.client.post(reverse('accounts:documents_assistance'), {
            'assistance_full_name': applicant_name,
            'assistance_mobile': '9820012345',
            'assistance_email': applicant_email,
            'assistance_agency': 'Verma Real Estate',
            'assistance_city': 'Mumbai',
            'assistance_message': 'Need assistance with Gumasta license.',
        })
        self.assertRedirects(success_post, reverse('accounts:register'))

        # Confirm database record created in DocumentsPendingLead
        self.assertTrue(DocumentsPendingLead.objects.filter(email_address=applicant_email).exists())
        lead_record = DocumentsPendingLead.objects.get(email_address=applicant_email)
        self.assertEqual(lead_record.full_name, applicant_name)
        self.assertEqual(lead_record.city_name, 'Mumbai')
        self.assertEqual(lead_record.status, 'NEW')
        self.assertTrue(lead_record.lead_id.startswith('DPL-'))

        # Confirm Company Gmail received internal notification email
        company_notif = mail.outbox[-1]
        self.assertEqual(company_notif.subject, "[THF] Government/Business Registration Documents Assistance Required")
        self.assertNotIn("lead", company_notif.subject.lower())
        self.assertNotIn("lead", company_notif.body.lower())
        self.assertIn(applicant_name, company_notif.body)
        self.assertIn(applicant_email, company_notif.body)

        # Verify CompanyNotificationLog entry
        self.assertTrue(CompanyNotificationLog.objects.filter(lead_ref=lead_record.lead_id, status='SENT').exists())


from apps.accounts.models import DocumentsPendingLead, DocumentsPendingLeadStatusChoices

class DocumentsPendingAssistanceFormTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser(
            username='admin@example.com',
            email='admin@example.com',
            password='AdminPassword123!',
            first_name='Admin',
            last_name='User'
        )

    def test_independent_documents_pending_assistance_submission(self):
        # Step 1: Open Real Estate Partner registration page (no registration fields filled)
        reg_page = self.client.get(reverse('accounts:register'))
        self.assertEqual(reg_page.status_code, 200)

        # Step 2: Request & Verify OTP
        self.client.post(reverse('accounts:documents_assistance_send_otp'), {
            'email': 'ramesh@example.com',
            'name': 'Ramesh Kumar'
        })
        otp_obj, code = EmailOTP.generate_otp('ramesh@example.com', purpose=OTPPurposeChoices.DOCUMENT_ASSISTANCE, bypass_cooldown=True)
        self.client.post(reverse('accounts:documents_assistance_verify_otp'), {
            'email': 'ramesh@example.com',
            'otp': code
        })

        # Step 3: Fill in independent assistance form via AJAX POST
        assistance_data = {
            'assistance_full_name': 'Ramesh Kumar',
            'assistance_mobile': '9876543210',
            'assistance_email': 'ramesh@example.com',
            'assistance_agency': 'Kumar Real Estate',
            'assistance_city': 'Pune',
            'assistance_message': 'Currently applying for Gumasta license.',
        }

        response = self.client.post(
            reverse('accounts:documents_assistance'),
            data=assistance_data,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )

        # Step 4: Verify response
        self.assertEqual(response.status_code, 200)
        json_resp = response.json()
        self.assertTrue(json_resp.get('success'))

        # Step 5: Verify DocumentsPendingLead record created in DB
        lead = DocumentsPendingLead.objects.filter(email_address='ramesh@example.com').first()
        self.assertIsNotNone(lead)
        self.assertEqual(lead.full_name, 'Ramesh Kumar')
        self.assertEqual(lead.mobile_number, '9876543210')
        self.assertEqual(lead.agency_name, 'Kumar Real Estate')
        self.assertEqual(lead.city_name, 'Pune')
        self.assertEqual(lead.status, DocumentsPendingLeadStatusChoices.NEW)
        self.assertTrue(lead.lead_id.startswith('DPL-'))
        self.assertIsNotNone(lead.created_at)

        # Step 6: Verify NO User account created for this applicant
        self.assertFalse(User.objects.filter(email='ramesh@example.com').exists())

        # Step 7: Verify Company Gmail notification email dispatched
        self.assertGreaterEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[-1]
        self.assertEqual(sent_email.subject, "[THF] Government/Business Registration Documents Assistance Required")
        self.assertNotIn("lead", sent_email.subject.lower())
        self.assertNotIn("lead", sent_email.body.lower())
        self.assertIn('Ramesh Kumar', sent_email.body)
        self.assertIn('9876543210', sent_email.body)

        # Step 8: Verify lead appears in Admin Portal -> Documents Pending Leads
        self.client.force_login(self.admin_user)
        admin_list_res = self.client.get(reverse('accounts:admin_documents_pending_leads'))
        self.assertEqual(admin_list_res.status_code, 200)
        self.assertContains(admin_list_res, lead.lead_id)
        self.assertContains(admin_list_res, 'Ramesh Kumar')

        # Step 9: Verify Admin Detail View
        admin_detail_res = self.client.get(reverse('accounts:admin_documents_pending_detail', kwargs={'lead_id': lead.id}))
        self.assertEqual(admin_detail_res.status_code, 200)
        self.assertContains(admin_detail_res, 'Ramesh Kumar')
        self.assertContains(admin_detail_res, 'Pune')


    def test_documents_assistance_modal_workflow(self):
        from apps.accounts.models import DocumentsPendingLead

        # Request & Verify OTP
        self.client.post(reverse('accounts:documents_assistance_send_otp'), {
            'email': 'robert.applicant@example.com',
            'name': 'Robert Applicant'
        })
        otp_obj, code = EmailOTP.generate_otp('robert.applicant@example.com', purpose=OTPPurposeChoices.DOCUMENT_ASSISTANCE, bypass_cooldown=True)
        self.client.post(reverse('accounts:documents_assistance_verify_otp'), {
            'email': 'robert.applicant@example.com',
            'otp': code
        })

        # Submit assistance request form via AJAX modal submission
        response = self.client.post(
            reverse('accounts:documents_assistance'),
            {
                'assistance_full_name': 'Robert Applicant',
                'assistance_mobile': '9988776655',
                'assistance_email': 'robert.applicant@example.com',
                'assistance_agency': 'Apex Real Estate Services',
                'assistance_city': 'Pune',
                'assistance_message': 'Need assistance with Gumasta and GST registration.'
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )

        self.assertEqual(response.status_code, 200)
        json_data = response.json()
        self.assertTrue(json_data.get('success'))

        # Verify database record created in DocumentsPendingLead
        lead = DocumentsPendingLead.objects.filter(email_address='robert.applicant@example.com').first()
        self.assertIsNotNone(lead)
        self.assertEqual(lead.full_name, 'Robert Applicant')
        self.assertEqual(lead.mobile_number, '9988776655')
        self.assertEqual(lead.agency_name, 'Apex Real Estate Services')
        self.assertEqual(lead.city_name, 'Pune')
        self.assertEqual(lead.status, 'NEW')

        # Verify no User account was created for this assistance request
        self.assertFalse(User.objects.filter(email='robert.applicant@example.com').exists())

        # Verify internal email notification sent
        sent_email = [m for m in mail.outbox if "robert.applicant@example.com" in m.body or "Robert Applicant" in m.body][-1]

        self.assertEqual(sent_email.subject, "[THF] Government/Business Registration Documents Assistance Required")
        self.assertNotIn("lead", sent_email.subject.lower())
        self.assertNotIn("lead", sent_email.body.lower())
        self.assertIn("Robert Applicant", sent_email.body)
        self.assertIn("9988776655", sent_email.body)
        self.assertIn("robert.applicant@example.com", sent_email.body)
        self.assertIn("Apex Real Estate Services", sent_email.body)
        self.assertIn("Pune", sent_email.body)
        self.assertIn("Need assistance with Gumasta and GST registration.", sent_email.body)


class StateCityDropdownTestCase(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        from apps.locations.models import Country, State, District, City
        self.india, _ = Country.objects.get_or_create(iso_code='IN', defaults={'name': 'India'})
        self.maharashtra, _ = State.objects.get_or_create(name='Maharashtra', defaults={'code': 'MH', 'country': self.india})
        self.bihar, _ = State.objects.get_or_create(name='Bihar', defaults={'code': 'BR', 'country': self.india})

        self.thane_dist, _ = District.objects.get_or_create(state=self.maharashtra, name='Thane')
        self.mumbai_dist, _ = District.objects.get_or_create(state=self.maharashtra, name='Mumbai')
        self.patna_dist, _ = District.objects.get_or_create(state=self.bihar, name='Patna')

        self.thane_city, _ = City.objects.get_or_create(state=self.maharashtra, district=self.thane_dist, name='Thane', defaults={'slug': 'thane'})
        self.mumbai_city, _ = City.objects.get_or_create(state=self.maharashtra, district=self.mumbai_dist, name='Mumbai', defaults={'slug': 'mumbai'})
        self.patna_city, _ = City.objects.get_or_create(state=self.bihar, district=self.patna_dist, name='Patna', defaults={'slug': 'patna'})

        self.admin_user = User.objects.create_superuser(
            username='admin@housing.local',
            email='admin@housing.local',
            password='AdminPassword123!',
            role=RoleChoices.ADMIN
        )

    def test_01_register_page_renders_state_and_city_dropdowns(self):
        res = self.client.get(reverse('accounts:register'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id_business_state')
        self.assertContains(res, 'id_business_city')
        self.assertContains(res, 'Select State First')
        self.assertContains(res, 'Maharashtra')

    def test_02_api_cities_list_returns_cities_for_state(self):
        res = self.client.get(f"/api/locations/cities/?state=Maharashtra")
        self.assertEqual(res.status_code, 200)
        json_data = res.json()
        cities = [c['name'] for c in json_data.get('cities', [])]
        self.assertIn('Thane', cities)
        self.assertIn('Mumbai', cities)
        self.assertNotIn('Patna', cities)

    def test_03_registration_success_with_valid_state_and_city(self):
        doc_file = SimpleUploadedFile("gumasta.pdf", b"%PDF-1.4 dummy content", content_type="application/pdf")
        post_data = {
            'first_name': 'Agent',
            'last_name': 'Thane',
            'email': 'agent.thane@example.com',
            'phone': '9876500001',
            'password': 'Password123!',
            'confirm_password': 'Password123!',
            'role': RoleChoices.PARTNER,
            'agency_name': 'Thane Properties',
            'business_address': 'Shop 1, Main Road, Thane West',
            'business_state': 'Maharashtra',
            'business_city': 'Thane',
            'business_pincode': '400601',
            'declaration_accepted': True,
            'doc_category_1': PartnerDocumentTypeChoices.GUMASTA,
            'doc_file_1': doc_file,
        }
        res = self.client.post(reverse('accounts:register'), post_data)
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.url, reverse('accounts:verify_otp'))

        otp_obj, otp_code = EmailOTP.generate_otp('agent.thane@example.com', purpose=OTPPurposeChoices.REGISTER, bypass_cooldown=True)
        verify_res = self.client.post(reverse('accounts:verify_otp'), {'otp': otp_code})
        self.assertEqual(verify_res.status_code, 302)

        user = User.objects.filter(email='agent.thane@example.com').first()
        self.assertIsNotNone(user)
        self.assertEqual(user.business_state, 'Maharashtra')
        self.assertEqual(user.business_city, 'Thane')

    def test_04_registration_rejected_missing_state(self):
        doc_file = SimpleUploadedFile("gumasta.pdf", b"%PDF-1.4 dummy content", content_type="application/pdf")
        post_data = {
            'first_name': 'Agent',
            'last_name': 'NoState',
            'email': 'agent.nostate@example.com',
            'phone': '9876500002',
            'password': 'Password123!',
            'confirm_password': 'Password123!',
            'role': RoleChoices.PARTNER,
            'business_address': 'Some Address',
            'business_state': '',
            'business_city': 'Thane',
            'business_pincode': '400601',
            'declaration_accepted': True,
            'doc_file_1': doc_file,
        }
        res = self.client.post(reverse('accounts:register'), post_data)
        self.assertEqual(res.status_code, 200)
        self.assertIn('Please select a State.', res.content.decode())

    def test_05_registration_rejected_missing_city(self):
        doc_file = SimpleUploadedFile("gumasta.pdf", b"%PDF-1.4 dummy content", content_type="application/pdf")
        post_data = {
            'first_name': 'Agent',
            'last_name': 'NoCity',
            'email': 'agent.nocity@example.com',
            'phone': '9876500003',
            'password': 'Password123!',
            'confirm_password': 'Password123!',
            'role': RoleChoices.PARTNER,
            'business_address': 'Some Address',
            'business_state': 'Maharashtra',
            'business_city': '',
            'business_pincode': '400601',
            'declaration_accepted': True,
            'doc_file_1': doc_file,
        }
        res = self.client.post(reverse('accounts:register'), post_data)
        self.assertEqual(res.status_code, 200)
        self.assertIn('Please select a City.', res.content.decode())

    def test_06_registration_rejected_invalid_city_for_state(self):
        doc_file = SimpleUploadedFile("gumasta.pdf", b"%PDF-1.4 dummy content", content_type="application/pdf")
        post_data = {
            'first_name': 'Agent',
            'last_name': 'Mismatch',
            'email': 'agent.mismatch@example.com',
            'phone': '9876500004',
            'password': 'Password123!',
            'confirm_password': 'Password123!',
            'role': RoleChoices.PARTNER,
            'business_address': 'Some Address',
            'business_state': 'Maharashtra',
            'business_city': 'Patna',  # Patna belongs to Bihar, not Maharashtra
            'business_pincode': '400601',
            'declaration_accepted': True,
            'doc_file_1': doc_file,
        }
        res = self.client.post(reverse('accounts:register'), post_data)
        self.assertEqual(res.status_code, 200)
        self.assertIn('Selected city does not belong to the selected state.', res.content.decode())

    def test_07_admin_panel_displays_state_and_city(self):
        user = User.objects.create_user(
            username='partner.test@example.com',
            email='partner.test@example.com',
            password='Password123!',
            role=RoleChoices.PARTNER,
            business_state='Maharashtra',
            business_city='Thane'
        )
        self.client.force_login(self.admin_user)

        res = self.client.get(reverse('accounts:admin_partner_applications') + "?q=Thane")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Thane')


class PostPropertyPermissionTestCase(TestCase):
    def setUp(self):
        from apps.accounts.permissions import can_post_property
        self.can_post_property = can_post_property

    def test_01_logged_out_cannot_post(self):
        can_post, _ = self.can_post_property(None)
        self.assertFalse(can_post)

    def test_02_customer_cannot_post(self):
        customer = User.objects.create_user(username='cust@housing.local', role=RoleChoices.CUSTOMER)
        can_post, _ = self.can_post_property(customer)
        self.assertFalse(can_post)

    def test_03_pending_partner_cannot_post(self):
        pending = User.objects.create_user(username='pending@housing.local', role=RoleChoices.PARTNER, partner_approval_status='PENDING')
        can_post, _ = self.can_post_property(pending)
        self.assertFalse(can_post)

    def test_04_rejected_partner_cannot_post(self):
        rejected = User.objects.create_user(username='rejected@housing.local', role=RoleChoices.PARTNER, partner_approval_status='REJECTED')
        can_post, _ = self.can_post_property(rejected)
        self.assertFalse(can_post)

    def test_05_suspended_partner_cannot_post(self):
        suspended = User.objects.create_user(username='suspended@housing.local', role=RoleChoices.PARTNER, partner_approval_status='APPROVED', status='SUSPENDED', is_active=False)
        can_post, _ = self.can_post_property(suspended)
        self.assertFalse(can_post)

    def test_06_approved_active_partner_can_post(self):
        approved = User.objects.create_user(username='approved@housing.local', role=RoleChoices.PARTNER, partner_approval_status='APPROVED', status='ACTIVE', is_active=True)
        can_post, _ = self.can_post_property(approved)
        self.assertTrue(can_post)

    def test_07_approved_inactive_partner_cannot_post(self):
        inactive_approved = User.objects.create_user(username='inactive@housing.local', role=RoleChoices.PARTNER, partner_approval_status='APPROVED', is_active=False)
        can_post, _ = self.can_post_property(inactive_approved)
        self.assertFalse(can_post)


class PartnerDocumentUploadTestCase(TestCase):
    def setUp(self):
        from apps.accounts.models import PartnerDocument
        self.partner = User.objects.create_user(
            username='docupload_partner@housing.local',
            email='docupload_partner@housing.local',
            password='Password123!',
            role=RoleChoices.PARTNER,
            partner_approval_status='ADDITIONAL_DOCS_REQUIRED'
        )

    def test_upload_valid_document_success(self):
        self.client.login(username='docupload_partner@housing.local', password='Password123!')
        doc_file = SimpleUploadedFile("gumasta_cert.pdf", b"%PDF-1.4 sample content", content_type="application/pdf")
        res = self.client.post(reverse('accounts:partner_upload_document'), {
            'document_type': PartnerDocumentTypeChoices.GUMASTA,
            'document_file': doc_file
        })
        self.assertEqual(res.status_code, 302)
        self.partner.refresh_from_db()
        self.assertEqual(self.partner.partner_approval_status, 'UNDER_VERIFICATION')
        self.assertEqual(self.partner.partner_documents.count(), 1)
        doc = self.partner.partner_documents.first()
        self.assertEqual(doc.document_type, PartnerDocumentTypeChoices.GUMASTA)

    def test_upload_oversized_document_rejected(self):
        self.client.login(username='docupload_partner@housing.local', password='Password123!')
        # 6 MB file
        large_content = b"0" * (6 * 1024 * 1024)
        doc_file = SimpleUploadedFile("large_file.pdf", large_content, content_type="application/pdf")
        res = self.client.post(reverse('accounts:partner_upload_document'), {
            'document_type': PartnerDocumentTypeChoices.GUMASTA,
            'document_file': doc_file
        })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.partner.partner_documents.count(), 0)

    def test_upload_unsupported_format_rejected(self):
        self.client.login(username='docupload_partner@housing.local', password='Password123!')
        doc_file = SimpleUploadedFile("malware.exe", b"executable content", content_type="application/x-msdownload")
        res = self.client.post(reverse('accounts:partner_upload_document'), {
            'document_type': PartnerDocumentTypeChoices.GUMASTA,
            'document_file': doc_file
        })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.partner.partner_documents.count(), 0)


