import io
import datetime
from PIL import Image
from django.test import TestCase, Client
from django.template import Context
from django.urls import reverse
from unittest.mock import patch, MagicMock
from apps.accounts.models import User, RoleChoices
from apps.locations.models import State, City, Locality
from apps.properties.models import (
    Property, PropertyType, Amenity, PropertyAmenity, PropertyMedia, CRMPropertyMapping,
    ListingPurposeChoices, PropertyCategoryChoices, ListingStateChoices,
    FurnishingChoices, PossessionStatusChoices
)
from apps.engagements.models import Favorite, Enquiry, PropertyVisit

Context.__copy__ = lambda self: self

class HousingCloneComprehensiveTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(
            username='testowner',
            email='owner@example.com',
            password='Password123',
            role=RoleChoices.OWNER,
            partner_approval_status='APPROVED'
        )
        self.agent = User.objects.create_user(
            username='testagent',
            email='agent@example.com',
            password='Password123',
            role=RoleChoices.AGENT
        )
        self.buyer = User.objects.create_user(
            username='testbuyer',
            email='buyer@example.com',
            password='Password123',
            role=RoleChoices.BUYER
        )
        self.tenant = User.objects.create_user(
            username='testtenant',
            email='tenant@example.com',
            password='Password123',
            role=RoleChoices.TENANT
        )

        self.state, _ = State.objects.get_or_create(code='MH', defaults={'name': 'Maharashtra'})
        self.city_mumbai = City.objects.create(state=self.state, name='Mumbai', slug='mumbai', is_active=True, is_popular=True)
        self.city_pune = City.objects.create(state=self.state, name='Pune', slug='pune', is_active=True, is_popular=True)

        self.locality_powai = Locality.objects.create(city=self.city_mumbai, name='Powai', slug='powai', pincode='400076')
        self.locality_bandra = Locality.objects.create(city=self.city_mumbai, name='Bandra', slug='bandra', pincode='400050')

        self.apt_type = PropertyType.objects.create(name='Apartment', slug='apartment', category=PropertyCategoryChoices.RESIDENTIAL)
        self.comm_type = PropertyType.objects.create(name='Office Space', slug='office-space', category=PropertyCategoryChoices.COMMERCIAL)

        self.amenity_gym = Amenity.objects.create(name='Gymnasium', slug='gymnasium')
        self.amenity_pool = Amenity.objects.create(name='Swimming Pool', slug='swimming-pool')

        # 1. Active Buy Property
        self.prop_buy = Property.objects.create(
            title='Luxury 3 BHK Apartment in Bandra',
            slug='luxury-3bhk-bandra',
            description='Spacious 3 BHK with sea view and top-tier amenities',
            listing_purpose=ListingPurposeChoices.BUY,
            property_category=PropertyCategoryChoices.RESIDENTIAL,
            property_type=self.apt_type,
            owner=self.owner,
            posted_by_user=self.owner,
            price=25000000.00,
            bhk=3,
            carpet_area=1500.00,
            furnishing=FurnishingChoices.FULLY_FURNISHED,
            possession_status=PossessionStatusChoices.READY_TO_MOVE,
            address='Bandstand',
            city=self.city_mumbai,
            locality=self.locality_bandra,
            pincode='400050',
            latitude=19.0596,
            longitude=72.8295,
            listing_state=ListingStateChoices.ACTIVE,
            verification_state='VERIFIED'
        )
        PropertyAmenity.objects.create(property=self.prop_buy, amenity=self.amenity_gym)
        PropertyAmenity.objects.create(property=self.prop_buy, amenity=self.amenity_pool)

        # 2. Active Rent Property
        self.prop_rent = Property.objects.create(
            title='Furnished 2 BHK Rental in Powai',
            slug='furnished-2bhk-rent-powai',
            description='Ready to move 2 BHK near Powai lake',
            listing_purpose=ListingPurposeChoices.RENT,
            property_category=PropertyCategoryChoices.RESIDENTIAL,
            property_type=self.apt_type,
            owner=self.owner,
            posted_by_user=self.owner,
            rent=50000.00,
            bhk=2,
            carpet_area=1000.00,
            furnishing=FurnishingChoices.SEMI_FURNISHED,
            possession_status=PossessionStatusChoices.UNDER_CONSTRUCTION,
            address='Hiranandani',
            city=self.city_mumbai,
            locality=self.locality_powai,
            pincode='400076',
            listing_state=ListingStateChoices.ACTIVE
        )

        # 3. Draft Property (hidden publicly)
        self.prop_draft = Property.objects.create(
            title='Draft Property',
            slug='draft-property',
            description='Draft description',
            listing_purpose=ListingPurposeChoices.BUY,
            property_category=PropertyCategoryChoices.RESIDENTIAL,
            property_type=self.apt_type,
            owner=self.owner,
            posted_by_user=self.owner,
            price=10000000.00,
            bhk=1,
            carpet_area=500.00,
            address='Draft Address',
            city=self.city_mumbai,
            locality=self.locality_powai,
            listing_state=ListingStateChoices.DRAFT
        )

    def test_public_listing_and_catalog(self):
        """Phase 6 & 7: Test catalog listing views, buy/rent filtering, and search engine."""
        response = self.client.get(reverse('properties:list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.prop_buy.title)
        self.assertNotContains(response, self.prop_draft.title)

        # Search by city and BHK
        response = self.client.get(reverse('properties:search'), {'city': 'mumbai', 'bhk': '3'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.prop_buy.title)
        self.assertNotContains(response, self.prop_rent.title)

    def test_property_details_and_engagements(self):
        """Phase 8: Test property details, enquiries, visit scheduling, and favorites."""
        detail_url = reverse('properties:detail', kwargs={'slug': self.prop_buy.slug})
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.prop_buy.title)

        # Enquiry submission with OTP verification
        self.client.force_login(self.buyer)
        inquiry_url = reverse('engagements:send-inquiry', kwargs={'slug': self.prop_buy.slug})
        response = self.client.post(inquiry_url, {'message': 'Interested in buying.'}, follow=True)
        self.assertEqual(response.status_code, 200)

        from apps.services.models import EmailOTP, OTPPurposeChoices
        otp_obj, code = EmailOTP.generate_otp(self.buyer.email, purpose=OTPPurposeChoices.PROPERTY_INTEREST, user=self.buyer, property_obj=self.prop_buy, bypass_cooldown=True)
        verify_url = reverse('engagements:verify-property-interest-otp', kwargs={'pk': self.prop_buy.id})
        verify_res = self.client.post(verify_url, {'otp': code}, follow=True)
        self.assertEqual(verify_res.status_code, 200)
        self.assertEqual(Enquiry.objects.filter(property=self.prop_buy, sender_user=self.buyer).count(), 1)

        # Visit scheduling
        visit_url = reverse('engagements:schedule-visit', kwargs={'slug': self.prop_buy.slug})
        future_date = (datetime.date.today() + datetime.timedelta(days=2)).strftime('%Y-%m-%d')
        response = self.client.post(visit_url, {'visit_date': future_date, 'visit_time': '10:00'}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PropertyVisit.objects.filter(property=self.prop_buy, visitor_user=self.buyer).count(), 1)

    def test_submission_permissions_and_workflow(self):
        """Phase 9: Test role-based submission, draft saving, admin approval submission, and editing moderation."""
        post_url = reverse('properties:post-property')

        # Buyer access denied
        self.client.force_login(self.buyer)
        response = self.client.get(post_url)
        self.assertEqual(response.status_code, 302)

        # Owner save as draft
        self.client.force_login(self.owner)
        response = self.client.post(post_url, {
            'title': 'New Test Draft',
            'description': 'Draft',
            'listing_purpose': 'BUY',
            'property_type': str(self.apt_type.id),
            'price': '7000000',
            'bhk': '2',
            'carpet_area': '800',
            'city': str(self.city_mumbai.id),
            'locality': str(self.locality_powai.id),
            'address': 'Test',
            'action': 'draft'
        })
        self.assertTrue(Property.objects.filter(title='New Test Draft', listing_state=ListingStateChoices.DRAFT).exists())

        # Owner edit active property triggers re-review
        edit_url = reverse('properties:edit', kwargs={'slug': self.prop_buy.slug})
        response = self.client.post(edit_url, {
            'title': 'Updated Luxury 3 BHK',
            'price': '26000000',
            'state': str(self.state.id),
            'city': str(self.city_mumbai.id),
            'locality': str(self.locality_bandra.id)
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.prop_buy.refresh_from_db()
        self.assertEqual(self.prop_buy.listing_state, ListingStateChoices.PENDING_APPROVAL)

    def test_dynamic_form_fields_admin_and_public_api(self):
        """Test creating, editing, and fetching dynamic property form fields and options."""
        admin_user = User.objects.create_superuser(username='admin', email='admin@example.com', password='Password123')
        self.client.force_login(admin_user)

        # 1. Create new field via admin API (Parking Availability)
        create_url = reverse('properties:api-admin-property-fields')
        response = self.client.post(create_url, {
            'key': 'parking_availability',
            'label': 'Parking Availability',
            'type': 'select',
            'required': True,
            'order': 5,
            'applicable_categories': ['RESIDENTIAL'],
            'applicable_listing_types': ['BUY', 'RENT']
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        field_id = data['id']

        # 2. Add options to the field
        options_url = reverse('properties:api-admin-property-field-options', kwargs={'pk': field_id})
        response = self.client.post(options_url, {
            'options': [
                {'label': 'Available', 'value': 'yes', 'order': 0},
                {'label': 'Not Available', 'value': 'no', 'order': 1}
            ]
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)

        # 3. Fetch public configuration API
        public_url = reverse('properties:api-property-fields')
        response = self.client.get(public_url, {'category': 'RESIDENTIAL', 'listing_type': 'BUY'})
        self.assertEqual(response.status_code, 200)
        pub_data = response.json()
        self.assertTrue(pub_data['success'])
        fields_list = pub_data['data']['fields']
        field_keys = [f['key'] for f in fields_list]
        self.assertIn('parking_availability', field_keys)

        # 4. Test disable status
        status_url = reverse('properties:api-admin-property-field-status', kwargs={'pk': field_id})
        response = self.client.patch(status_url, {'is_active': False}, content_type='application/json')
        self.assertEqual(response.status_code, 200)

        # 5. Verify disabled field is not returned in public config
        response = self.client.get(public_url, {'category': 'RESIDENTIAL', 'listing_type': 'BUY'})
        pub_data = response.json()
        field_keys = [f['key'] for f in pub_data['data']['fields']]
        self.assertNotIn('parking_availability', field_keys)


class CRMIntegrationTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.api_url = reverse('properties:api-crm-properties')
        from apps.properties.integration_views import get_crm_api_key
        self.api_key = get_crm_api_key()
        self.auth_headers = {'HTTP_AUTHORIZATION': f'Bearer {self.api_key}'}

        self.state, _ = State.objects.get_or_create(code='MH', defaults={'name': 'Maharashtra', 'is_active': True})
        self.state.is_active = True
        self.state.save()

        self.city, _ = City.objects.get_or_create(name='Thane', defaults={'state': self.state, 'slug': 'thane', 'is_active': True})
        self.city.is_active = True
        self.city.save()

        self.locality, _ = Locality.objects.get_or_create(name='Thane West', city=self.city, defaults={'slug': 'thane-west', 'pincode': '400607', 'is_active': True})
        self.locality.is_active = True
        self.locality.save()

        self.apt_type, _ = PropertyType.objects.get_or_create(slug='apartment', defaults={'name': 'Apartment', 'category': PropertyCategoryChoices.RESIDENTIAL})
        self.amenity, _ = Amenity.objects.get_or_create(slug='gymnasium', defaults={'name': 'Gymnasium'})

        self.valid_payload = {
            "external_crm_id": "PROP-1025",
            "event_type": "created",
            "property": {
                "title": "Luxury 3 BHK Apartment",
                "description": "Spacious residential apartment.",
                "listing_purpose": "BUY",
                "property_category": "RESIDENTIAL",
                "property_type_slug": "apartment",
                "pricing": {
                    "price": 14500000,
                    "rent": None,
                    "security_deposit": None,
                    "maintenance_fee": 3500
                },
                "specifications": {
                    "bhk": 3,
                    "bedrooms": 3,
                    "bathrooms": 3,
                    "balconies": 2,
                    "carpet_area": 1250,
                    "built_up_area": 1500,
                    "area_unit": "SQFT",
                    "furnishing": "SEMI_FURNISHED",
                    "floor_number": 12,
                    "total_floors": 24,
                    "facing": "EAST",
                    "property_age": "ONE_TO_5_YEARS",
                    "possession_status": "READY_TO_MOVE"
                },
                "location": {
                    "address": "Ghodbunder Road, Thane West",
                    "landmark": "Near Viviana Mall",
                    "pincode": "400607",
                    "state_name": "Maharashtra",
                    "city_name": "Thane",
                    "locality_name": "Thane West",
                    "latitude": 19.2183,
                    "longitude": 72.9781
                },
                "agent_info": {
                    "full_name": "Rajesh Sharma",
                    "email": "agent@example.com",
                    "phone": "9876543210"
                },
                "amenities": [
                    "gymnasium"
                ]
            }
        }

    def test_01_valid_new_crm_property(self):
        """1. Valid new CRM property creation automatically publishes and features property."""
        response = self.client.post(self.api_url, self.valid_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['action'], 'created')
        self.assertEqual(data['listing_state'], 'ACTIVE')

        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.listing_state, ListingStateChoices.ACTIVE)
        self.assertTrue(mapping.property.is_featured)

    def test_02_valid_existing_property_update(self):
        """2. Valid existing property update."""
        self.client.post(self.api_url, self.valid_payload, content_type='application/json', **self.auth_headers)

        updated_payload = dict(self.valid_payload)
        updated_payload['property']['title'] = "Updated Luxury 3 BHK Apartment"
        updated_payload['event_type'] = "updated"

        response = self.client.post(self.api_url, updated_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['action'], 'updated')

        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.title, "Updated Luxury 3 BHK Apartment")

    def test_03_duplicate_request(self):
        """3. Duplicate request handling (UPSERT)."""
        res1 = self.client.post(self.api_url, self.valid_payload, content_type='application/json', **self.auth_headers)
        res2 = self.client.post(self.api_url, self.valid_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(res1.status_code, 201)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(Property.objects.filter(title="Luxury 3 BHK Apartment").count(), 1)

    def test_04_invalid_token(self):
        """4. Invalid Bearer token."""
        headers = {'HTTP_AUTHORIZATION': 'Bearer invalid_secret_token'}
        response = self.client.post(self.api_url, self.valid_payload, content_type='application/json', **headers)
        self.assertEqual(response.status_code, 401)

    def test_05_missing_token(self):
        """5. Missing token."""
        response = self.client.post(self.api_url, self.valid_payload, content_type='application/json')
        self.assertEqual(response.status_code, 401)

    def test_06_missing_mandatory_fields(self):
        """6. Missing mandatory property fields (e.g. title)."""
        bad_payload = dict(self.valid_payload)
        bad_payload['property'] = dict(bad_payload['property'])
        bad_payload['property']['title'] = ""
        response = self.client.post(self.api_url, bad_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 400)

    def test_07_unknown_property_type(self):
        """7. Unknown property type slug."""
        bad_payload = dict(self.valid_payload)
        bad_payload['property'] = dict(bad_payload['property'])
        bad_payload['property']['property_type_slug'] = "nonexistent-type"
        response = self.client.post(self.api_url, bad_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 422)

    def test_08_unknown_state_city(self):
        """8. Unknown state or city."""
        bad_payload = dict(self.valid_payload)
        bad_payload['property'] = dict(bad_payload['property'])
        bad_payload['property']['location'] = dict(bad_payload['property']['location'])
        bad_payload['property']['location']['state_name'] = "UnknownState"
        response = self.client.post(self.api_url, bad_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 422)

    def test_09_invalid_location_hierarchy(self):
        """9. Invalid location hierarchy."""
        bad_payload = dict(self.valid_payload)
        bad_payload['property'] = dict(bad_payload['property'])
        bad_payload['property']['location'] = dict(bad_payload['property']['location'])
        bad_payload['property']['location']['city_name'] = "NonExistentCity"
        response = self.client.post(self.api_url, bad_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 422)

    @patch('apps.properties.integration_views.is_safe_media_url', return_value=(True, "Safe URL"))
    @patch('apps.properties.integration_views.requests.get')
    def test_10_valid_image_upload(self, mock_get, mock_safe_url):
        """10. Valid image download & upload."""
        img_buf = io.BytesIO()
        Image.new('RGB', (10, 10), color='blue').save(img_buf, format='JPEG')
        valid_jpeg_bytes = img_buf.getvalue()

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.headers = {'Content-Length': str(len(valid_jpeg_bytes))}
        mock_resp.content = valid_jpeg_bytes
        mock_get.return_value = mock_resp

        payload = dict(self.valid_payload)
        payload['property']['images'] = [
            {'url': 'https://images.example.com/photo1.jpg', 'caption': 'Living Room', 'display_order': 1, 'is_thumbnail': True}
        ]

        response = self.client.post(self.api_url, payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.media.count(), 1)
        self.assertIsNotNone(mapping.property.thumbnail_media)

    @patch('apps.properties.integration_views.is_safe_media_url', return_value=(True, "Safe URL"))
    @patch('apps.properties.integration_views.requests.get')
    def test_11_image_larger_than_5mb(self, mock_get, mock_safe_url):
        """11. Image larger than 5 MB."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.headers = {'Content-Length': '6000000'} # > 5MB
        mock_resp.content = b'a' * 6000000
        mock_get.return_value = mock_resp

        payload = dict(self.valid_payload)
        payload['property']['images'] = [
            {'url': 'https://images.example.com/large.jpg', 'caption': 'Large Image'}
        ]

        response = self.client.post(self.api_url, payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.media.count(), 0) # Oversized image skipped safely

    def test_12_unsupported_image_format(self):
        """12. Unsupported image format or URL scheme."""
        payload = dict(self.valid_payload)
        payload['property']['images'] = [
            {'url': 'ftp://images.example.com/photo.exe', 'caption': 'Bad URL'}
        ]
        response = self.client.post(self.api_url, payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.media.count(), 0)

    @patch('apps.properties.integration_views.is_safe_media_url', return_value=(True, "Safe URL"))
    @patch('apps.properties.integration_views.requests.get')
    def test_13_more_than_8_images(self, mock_get, mock_safe_url):
        """13. More than 8 images limits processing to 8."""
        img_buf = io.BytesIO()
        Image.new('RGB', (10, 10), color='blue').save(img_buf, format='JPEG')
        valid_jpeg_bytes = img_buf.getvalue()

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.headers = {'Content-Length': str(len(valid_jpeg_bytes))}
        mock_resp.content = valid_jpeg_bytes
        mock_get.return_value = mock_resp

        payload = dict(self.valid_payload)
        payload['property']['images'] = [
            {'url': f'https://images.example.com/img{i}.jpg', 'caption': f'Img {i}'} for i in range(12)
        ]

        response = self.client.post(self.api_url, payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.media.count(), 8)

    @patch('apps.properties.integration_views.is_safe_media_url', return_value=(True, "Safe URL"))
    @patch('apps.properties.integration_views.requests.get')
    def test_14_thumbnail_assignment(self, mock_get, mock_safe_url):
        """14. Thumbnail assignment via is_thumbnail flag."""
        img_buf = io.BytesIO()
        Image.new('RGB', (10, 10), color='blue').save(img_buf, format='JPEG')
        valid_jpeg_bytes = img_buf.getvalue()

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.headers = {'Content-Length': str(len(valid_jpeg_bytes))}
        mock_resp.content = valid_jpeg_bytes
        mock_get.return_value = mock_resp

        payload = dict(self.valid_payload)
        payload['property']['images'] = [
            {'url': 'https://images.example.com/img1.jpg', 'is_thumbnail': False},
            {'url': 'https://images.example.com/img2.jpg', 'is_thumbnail': True}
        ]

        response = self.client.post(self.api_url, payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertIsNotNone(mapping.property.thumbnail_media)

    @patch('apps.properties.integration_views.is_safe_media_url', return_value=(True, "Safe URL"))
    @patch('apps.properties.integration_views.requests.get')
    def test_15_failed_image_download(self, mock_get, mock_safe_url):
        """15. Failed image download resilience."""
        import requests
        mock_get.side_effect = requests.exceptions.Timeout("Connection timed out")

        payload = dict(self.valid_payload)
        payload['property']['images'] = [
            {'url': 'https://images.example.com/timeout.jpg'}
        ]

        response = self.client.post(self.api_url, payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        mapping = CRMPropertyMapping.objects.get(external_crm_id="PROP-1025")
        self.assertEqual(mapping.property.media.count(), 0)

    def test_16_crm_property_automatic_publishing_and_featuring(self):
        """16. CRM imported property is automatically ACTIVE, featured, and visible in public catalog & homepage."""
        self.client.post(self.api_url, self.valid_payload, content_type='application/json', **self.auth_headers)
        prop = Property.objects.get(title="Luxury 3 BHK Apartment")
        self.assertEqual(prop.listing_state, ListingStateChoices.ACTIVE)
        self.assertTrue(prop.is_featured)

        # Appears in public queryset
        self.assertIn(prop, Property.objects.public())

        # Appears on homepage featured properties section
        home_res = self.client.get(reverse('home'))
        self.assertEqual(home_res.status_code, 200)
        self.assertContains(home_res, prop.title)

    def test_17_partner_web_submission_isolation(self):
        """17. Direct partner web form submission still requires admin approval (PENDING_APPROVAL)."""
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        img_buf = io.BytesIO()
        Image.new('RGB', (100, 100), color='blue').save(img_buf, format='JPEG')
        img_buf.seek(0)
        test_img = SimpleUploadedFile('cover.jpg', img_buf.read(), content_type='image/jpeg')

        partner_user = User.objects.create_user(
            username='partner_web_user',
            email='partner_web@example.com',
            password='Password123',
            role=RoleChoices.PARTNER,
            partner_approval_status='APPROVED'
        )
        self.client.force_login(partner_user)

        post_url = reverse('properties:post-property')
        response = self.client.post(post_url, {
            'title': 'Partner Web Submitted Flat',
            'description': 'Submitted via web form',
            'listing_purpose': 'BUY',
            'property_type': str(self.apt_type.id),
            'price': '8500000',
            'bhk': '2',
            'carpet_area': '900',
            'city': str(self.city.id),
            'locality': str(self.locality.id),
            'address': 'Web Form Address',
            'action': 'submit',
            'images': [test_img]
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        web_prop = Property.objects.get(title='Partner Web Submitted Flat')
        self.assertEqual(web_prop.listing_state, ListingStateChoices.PENDING_APPROVAL)
        self.assertNotIn(web_prop, Property.objects.public())

    def test_18_concurrent_duplicate_requests(self):
        """18. Concurrent duplicate requests safety via database uniqueness."""
        from django.db import IntegrityError
        test_user = User.objects.create_user(username='dummy_user', email='dummy@example.com', password='Password123')
        mapping1 = CRMPropertyMapping.objects.create(
            property=Property.objects.create(
                title="P1", slug="p1", description="D1",
                property_type=self.apt_type, owner=test_user, posted_by_user=test_user,
                carpet_area=1000, address="A1", city=self.city, locality=self.locality
            ),
            external_crm_id="UNIQUE-CRM-100"
        )
        with self.assertRaises(IntegrityError):
            CRMPropertyMapping.objects.create(
                property=Property.objects.create(
                    title="P2", slug="p2", description="D2",
                    property_type=self.apt_type, owner=test_user, posted_by_user=test_user,
                    carpet_area=1000, address="A2", city=self.city, locality=self.locality
                ),
                external_crm_id="UNIQUE-CRM-100"
            )

    def test_19_automatic_property_deletion_sync(self):
        """19. Deleting property via CRM payload automatically removes property and mapping from THF."""
        response = self.client.post(self.api_url, self.valid_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Property.objects.filter(title="Luxury 3 BHK Apartment").exists())
        self.assertTrue(CRMPropertyMapping.objects.filter(external_crm_id="PROP-1025").exists())

        del_payload = {
            "external_crm_id": "PROP-1025",
            "event_type": "deleted"
        }
        del_response = self.client.post(self.api_url, del_payload, content_type='application/json', **self.auth_headers)
        self.assertEqual(del_response.status_code, 200)
        del_data = del_response.json()
        self.assertTrue(del_data['success'])
        self.assertEqual(del_data['action'], 'deleted')

        self.assertFalse(Property.objects.filter(title="Luxury 3 BHK Apartment").exists())
        self.assertFalse(CRMPropertyMapping.objects.filter(external_crm_id="PROP-1025").exists())

