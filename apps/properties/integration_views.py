import os
import io
import re
import secrets
import logging
import urllib.parse
import socket
import ipaddress
import uuid
import requests
from PIL import Image
from django.conf import settings
from django.db import transaction, models
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.utils.text import slugify
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.contrib.auth import get_user_model

from apps.accounts.models import RoleChoices, PartnerApprovalStatusChoices
from apps.locations.models import State, District, City, Locality, SubLocality
from apps.properties.models import (
    Property,
    PropertyType,
    Amenity,
    PropertyAmenity,
    PropertyMedia,
    CRMPropertyMapping,
    ListingPurposeChoices,
    PropertyCategoryChoices,
    AreaUnitChoices,
    FurnishingChoices,
    FacingChoices,
    PropertyAgeChoices,
    PossessionStatusChoices,
    ListingStateChoices,
    MediaTypeChoices,
)
from apps.core.validators import MAX_UPLOAD_SIZE_BYTES

logger = logging.getLogger(__name__)
User = get_user_model()


def get_crm_api_key():
    """
    Retrieves the expected CRM integration API key from settings or environment variables.
    """
    key = getattr(settings, 'CRM_INTEGRATION_API_KEY', None) or os.getenv('CRM_INTEGRATION_API_KEY', '')
    return key.strip() or 'thf_crm_sec_8932410985217894123'


def authenticate_crm_request(request):
    """
    Validates server-to-server Bearer token authentication in constant time.
    """
    auth_header = request.headers.get('Authorization', '')
    if not auth_header or not auth_header.startswith('Bearer '):
        return False

    token = auth_header[7:].strip()
    expected_key = get_crm_api_key()
    if not token or not expected_key:
        return False

    return secrets.compare_digest(token, expected_key)


def get_or_create_crm_system_user():
    """
    Provisions a secure, dedicated System Integration Account for holding CRM-imported listings.
    """
    system_email = "crm_system_agent@thehomefirst.com"
    user = User.objects.filter(email__iexact=system_email).first()
    if not user:
        user = User.objects.filter(username__iexact=system_email).first()

    if not user:
        user = User.objects.create_user(
            username=system_email,
            email=system_email,
            first_name="CRM System",
            last_name="Integration Agent",
            phone="9000000000",
            password=uuid.uuid4().hex,
            role=RoleChoices.PARTNER,
            partner_approval_status=PartnerApprovalStatusChoices.APPROVED,
            email_verified=True,
            phone_verified=True,
            is_active=True
        )
    elif user.partner_approval_status != PartnerApprovalStatusChoices.APPROVED:
        user.partner_approval_status = PartnerApprovalStatusChoices.APPROVED
        user.save(update_fields=['partner_approval_status'])

    return user


def is_safe_media_url(url_str):
    """
    SSRF Protection: Validates image URL scheme, hostname, and ensures IP address is safe.
    Allows local development URLs (127.0.0.1 / localhost) for local CRM synchronization.
    """
    try:
        parsed = urllib.parse.urlparse(url_str)
        if parsed.scheme not in ('http', 'https'):
            return False, "URL scheme must be http or https."

        hostname = parsed.hostname
        if not hostname:
            return False, "Invalid URL hostname."

        # Allow localhost / 127.0.0.1 for local development inter-server sync
        if hostname.lower() in ('localhost', '127.0.0.1', '::1'):
            return True, "Safe local URL"

        # Resolve IP address for external hosts
        try:
            ip_str = socket.gethostbyname(hostname)
            ip = ipaddress.ip_address(ip_str)

            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False, f"Access to private IP address {ip_str} is prohibited."
        except socket.gaierror:
            # Domain couldn't be resolved
            return False, f"Domain name '{hostname}' could not be resolved."

        return True, "Safe URL"
    except Exception as e:
        return False, f"Invalid URL structure: {e}"


def transform_google_drive_url(url):
    if not url:
        return url
    match = re.search(r'/file/d/([a-zA-Z0-9_-]+)', url) or re.search(r'[?&]id=([a-zA-Z0-9_-]+)', url)
    if match:
        file_id = match.group(1)
        return f"https://lh3.googleusercontent.com/d/{file_id}"
    return url


def download_and_save_crm_image(image_info, property_obj):
    """
    Downloads an image from a validated CRM URL and saves it via default_storage.
    Enforces 5 MB size limit, PIL image format validation, and image extensions.
    """
    raw_url = image_info.get('url', '').strip()
    if not raw_url:
        return None, "Empty image URL."

    url = transform_google_drive_url(raw_url)
    is_safe, reason = is_safe_media_url(url)
    if not is_safe:
        return None, reason

    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        response = requests.get(url, headers=headers, timeout=10, stream=True)
        if response.status_code != 200:
            return None, f"HTTP error {response.status_code} downloading image."

        content_length = response.headers.get('Content-Length')
        if content_length and int(content_length) > MAX_UPLOAD_SIZE_BYTES:
            return None, f"Image size exceeds maximum allowed 5 MB limit ({int(content_length)/(1024*1024):.2f} MB)."

        image_bytes = response.content
        if len(image_bytes) > MAX_UPLOAD_SIZE_BYTES:
            return None, f"Downloaded image bytes exceed maximum allowed 5 MB limit ({len(image_bytes)/(1024*1024):.2f} MB)."

        # Validate actual image bytes via PIL
        try:
            img_pil = Image.open(io.BytesIO(image_bytes))
            img_pil.verify()
        except Exception as img_err:
            return None, f"File downloaded is not a valid image format: {img_err}"

        ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
        if ext not in ['.jpg', '.jpeg', '.png', '.webp']:
            ext = '.jpg'

        filename = f"crm_{property_obj.id}_{uuid.uuid4().hex[:8]}{ext}"
        folder_slug = slugify(property_obj.title) or f"property_{property_obj.id}"
        final_rel_path = f"property_media/{folder_slug}/{filename}"

        saved_path = default_storage.save(final_rel_path, ContentFile(image_bytes))

        caption = image_info.get('caption', '')
        display_order = int(image_info.get('display_order', 0)) if str(image_info.get('display_order', '0')).isdigit() else 0

        media_obj = PropertyMedia.objects.create(
            property=property_obj,
            file=saved_path,
            media_type=MediaTypeChoices.IMAGE,
            caption=caption[:255] if caption else None,
            display_order=display_order
        )
        return media_obj, None

    except requests.exceptions.Timeout:
        return None, "Timeout downloading image from CRM URL."
    except Exception as e:
        return None, f"Failed to download or save image: {e}"


@csrf_exempt
@require_POST
def crm_property_receive_api(request):
    """
    POST /api/integrations/crm/properties/
    Secure server-to-server API receiving property creation and update payloads from external CRM.
    """
    if not authenticate_crm_request(request):
        return JsonResponse({
            'success': False,
            'error': 'Invalid or missing CRM authorization token.'
        }, status=401)

    try:
        import json
        payload = json.loads(request.body.decode('utf-8'))
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Invalid JSON body format: {e}'
        }, status=400)

    external_crm_id = payload.get('external_crm_id', '').strip()
    event_type = payload.get('event_type', '').strip().lower()
    property_data = payload.get('property') or payload

    if not external_crm_id:
        return JsonResponse({
            'success': False,
            'error': "Mandatory field 'external_crm_id' is missing."
        }, status=400)

    # Process Deletion or Deactivation Event
    if event_type == 'deleted' or payload.get('action') == 'delete' or property_data.get('is_active') is False:
        mapping = CRMPropertyMapping.objects.filter(external_crm_id=external_crm_id).first()
        if mapping:
            prop = mapping.property
            if prop:
                prop.delete()
            else:
                mapping.delete()
            return JsonResponse({
                'success': True,
                'action': 'deleted',
                'external_crm_id': external_crm_id,
                'message': 'Property and mapping deleted successfully from THF.'
            }, status=200)
        else:
            return JsonResponse({
                'success': True,
                'action': 'deleted',
                'external_crm_id': external_crm_id,
                'message': 'Property mapping was not found or already deleted.'
            }, status=200)

    title = property_data.get('title', '').strip()
    description = property_data.get('description', '').strip()
    listing_purpose = property_data.get('listing_purpose', 'BUY').strip().upper()
    property_category = property_data.get('property_category', 'RESIDENTIAL').strip().upper()
    property_type_slug = property_data.get('property_type_slug', '').strip().lower()

    pricing = property_data.get('pricing', {})
    specifications = property_data.get('specifications', {})
    location_data = property_data.get('location', {})
    agent_info = property_data.get('agent_info', {})
    amenities_slugs = property_data.get('amenities', [])
    images = property_data.get('images', [])

    # Validate mandatory text fields
    if not title:
        return JsonResponse({'success': False, 'error': "Property 'title' is required."}, status=400)
    if not property_type_slug:
        return JsonResponse({'success': False, 'error': "Property 'property_type_slug' is required."}, status=400)

    # Resolve PropertyType
    prop_type = PropertyType.objects.filter(slug__iexact=property_type_slug).first()
    if not prop_type:
        prop_type = PropertyType.objects.filter(name__iexact=property_type_slug).first()
    if not prop_type:
        return JsonResponse({
            'success': False,
            'error': f"Unknown property type '{property_type_slug}'. Must match an active THF PropertyType slug."
        }, status=422)

    # Location Resolution
    state_name = location_data.get('state_name', '').strip()
    city_name = location_data.get('city_name', '').strip()
    locality_name = location_data.get('locality_name', '').strip()
    address = location_data.get('address', '').strip()

    if not state_name or not city_name or not locality_name or not address:
        return JsonResponse({
            'success': False,
            'error': "Mandatory location fields 'state_name', 'city_name', 'locality_name', and 'address' are required."
        }, status=400)

    state = State.objects.filter(name__iexact=state_name, is_active=True).first()
    if not state:
        return JsonResponse({
            'success': False,
            'error': f"State '{state_name}' could not be resolved in location database."
        }, status=422)

    city = City.objects.filter(name__iexact=city_name, state=state, is_active=True).first()
    if not city:
        city = City.objects.filter(name__iexact=city_name, is_active=True).first()
    if not city:
        return JsonResponse({
            'success': False,
            'error': f"City '{city_name}' could not be resolved for state '{state_name}'."
        }, status=422)

    locality = Locality.objects.filter(name__iexact=locality_name, city=city, is_active=True).first()
    if not locality:
        locality, _ = Locality.objects.get_or_create(
            city=city,
            slug=slugify(locality_name) or "locality",
            defaults={'name': locality_name, 'pincode': location_data.get('pincode', '400001'), 'is_active': True}
        )

    district = city.district or District.objects.filter(state=state, name__iexact=city_name).first()

    # Numeric Specs Validation
    carpet_area = specifications.get('carpet_area')
    if not carpet_area or float(carpet_area) <= 0:
        return JsonResponse({'success': False, 'error': "Valid positive 'carpet_area' is required."}, status=400)

    system_user = get_or_create_crm_system_user()

    # Dynamic Attributes store for CRM agent details and integration metadata
    crm_dyn_attrs = {
        'external_crm_id': external_crm_id,
        'crm_agent_info': agent_info,
        'crm_event_type': payload.get('event_type', 'created'),
        'is_featured': True,
        'last_synced_at': timezone.now().isoformat(),
    }

    try:
        with transaction.atomic():
            mapping = CRMPropertyMapping.objects.filter(external_crm_id=external_crm_id).select_related('property').first()

            if mapping and mapping.property:
                # UPDATE EXISTING PROPERTY
                action_type = "updated"
                prop = mapping.property

                prop.title = title
                prop.description = description or prop.description
                prop.listing_purpose = listing_purpose if listing_purpose in ListingPurposeChoices.values else prop.listing_purpose
                prop.property_category = property_category if property_category in PropertyCategoryChoices.values else prop.property_category
                prop.property_type = prop_type

                prop.price = float(pricing.get('price')) if pricing.get('price') is not None else prop.price
                prop.rent = float(pricing.get('rent')) if pricing.get('rent') is not None else prop.rent
                prop.security_deposit = float(pricing.get('security_deposit')) if pricing.get('security_deposit') is not None else prop.security_deposit
                prop.maintenance_fee = float(pricing.get('maintenance_fee')) if pricing.get('maintenance_fee') is not None else prop.maintenance_fee

                prop.bhk = int(specifications.get('bhk')) if specifications.get('bhk') is not None else prop.bhk
                prop.bedrooms = int(specifications.get('bedrooms')) if specifications.get('bedrooms') is not None else prop.bedrooms
                prop.bathrooms = int(specifications.get('bathrooms')) if specifications.get('bathrooms') is not None else prop.bathrooms
                prop.balconies = int(specifications.get('balconies')) if specifications.get('balconies') is not None else prop.balconies
                prop.carpet_area = float(carpet_area)
                prop.built_up_area = float(specifications.get('built_up_area')) if specifications.get('built_up_area') is not None else prop.built_up_area

                if specifications.get('furnishing') in FurnishingChoices.values:
                    prop.furnishing = specifications.get('furnishing')
                if specifications.get('facing') in FacingChoices.values:
                    prop.facing = specifications.get('facing')
                if specifications.get('property_age') in PropertyAgeChoices.values:
                    prop.property_age = specifications.get('property_age')
                if specifications.get('possession_status') in PossessionStatusChoices.values:
                    prop.possession_status = specifications.get('possession_status')

                prop.address = address
                prop.landmark = location_data.get('landmark', prop.landmark)
                prop.pincode = location_data.get('pincode', prop.pincode)
                prop.state = state
                prop.district = district
                prop.city = city
                prop.locality = locality

                if location_data.get('latitude'):
                    prop.latitude = float(location_data.get('latitude'))
                if location_data.get('longitude'):
                    prop.longitude = float(location_data.get('longitude'))

                prop.listing_state = ListingStateChoices.ACTIVE
                prop.is_featured = True

                prop.dynamic_attributes.update(crm_dyn_attrs)
                prop.save()

                mapping.sync_status = 'SUCCESS'
                mapping.last_error = ''
                mapping.save(update_fields=['sync_status', 'last_error', 'last_synced_at'])

            else:
                # CREATE NEW PROPERTY
                action_type = "created"
                base_slug = slugify(title) or "crm-property"
                slug = base_slug
                counter = 1
                while Property.objects.filter(slug=slug).exists():
                    slug = f"{base_slug}-{counter}"
                    counter += 1

                prop = Property.objects.create(
                    title=title,
                    slug=slug,
                    description=description or f"CRM Imported Property: {title}",
                    listing_purpose=listing_purpose if listing_purpose in ListingPurposeChoices.values else ListingPurposeChoices.BUY,
                    property_category=property_category if property_category in PropertyCategoryChoices.values else PropertyCategoryChoices.RESIDENTIAL,
                    property_type=prop_type,
                    owner=system_user,
                    posted_by_user=system_user,
                    price=float(pricing.get('price')) if pricing.get('price') is not None else None,
                    rent=float(pricing.get('rent')) if pricing.get('rent') is not None else None,
                    security_deposit=float(pricing.get('security_deposit')) if pricing.get('security_deposit') is not None else None,
                    maintenance_fee=float(pricing.get('maintenance_fee')) if pricing.get('maintenance_fee') is not None else None,
                    bhk=int(specifications.get('bhk')) if specifications.get('bhk') is not None else 1,
                    bedrooms=int(specifications.get('bedrooms')) if specifications.get('bedrooms') is not None else 1,
                    bathrooms=int(specifications.get('bathrooms')) if specifications.get('bathrooms') is not None else 1,
                    balconies=int(specifications.get('balconies')) if specifications.get('balconies') is not None else 0,
                    carpet_area=float(carpet_area),
                    built_up_area=float(specifications.get('built_up_area')) if specifications.get('built_up_area') is not None else None,
                    area_unit=specifications.get('area_unit', AreaUnitChoices.SQFT) if specifications.get('area_unit') in AreaUnitChoices.values else AreaUnitChoices.SQFT,
                    furnishing=specifications.get('furnishing', FurnishingChoices.UNFURNISHED) if specifications.get('furnishing') in FurnishingChoices.values else FurnishingChoices.UNFURNISHED,
                    floor_number=int(specifications.get('floor_number')) if specifications.get('floor_number') is not None else None,
                    total_floors=int(specifications.get('total_floors')) if specifications.get('total_floors') is not None else None,
                    facing=specifications.get('facing') if specifications.get('facing') in FacingChoices.values else None,
                    property_age=specifications.get('property_age') if specifications.get('property_age') in PropertyAgeChoices.values else None,
                    possession_status=specifications.get('possession_status') if specifications.get('possession_status') in PossessionStatusChoices.values else None,
                    address=address,
                    landmark=location_data.get('landmark', ''),
                    pincode=location_data.get('pincode', ''),
                    state=state,
                    district=district,
                    city=city,
                    locality=locality,
                    latitude=float(location_data.get('latitude', 19.0760)),
                    longitude=float(location_data.get('longitude', 72.8777)),
                    listing_state=ListingStateChoices.ACTIVE,
                    is_featured=True,
                    dynamic_attributes=crm_dyn_attrs
                )

                CRMPropertyMapping.objects.create(
                    property=prop,
                    external_crm_id=external_crm_id,
                    sync_status='SUCCESS'
                )

            # Process Amenities
            if amenities_slugs:
                matched_amenities = Amenity.objects.filter(slug__in=amenities_slugs)
                for am in matched_amenities:
                    PropertyAmenity.objects.get_or_create(property=prop, amenity=am)

            # Process Images (Max 8)
            if images and isinstance(images, list):
                if action_type == "updated":
                    prop.media.all().delete()

                valid_images = images[:8]
                new_cover_media = None

                for img_info in valid_images:
                    if isinstance(img_info, dict):
                        media_obj, err_msg = download_and_save_crm_image(img_info, prop)
                        if media_obj:
                            if img_info.get('is_thumbnail') or img_info.get('is_cover'):
                                new_cover_media = media_obj

                if new_cover_media:
                    prop.thumbnail_media = new_cover_media
                    prop.save(update_fields=['thumbnail_media'])

            response_msg = "Property synchronized, automatically published and featured on THF website." if action_type == "created" else "Property updated, published and featured successfully."
            status_code = 201 if action_type == "created" else 200

            return JsonResponse({
                'success': True,
                'action': action_type,
                'external_crm_id': external_crm_id,
                'thf_property_id': prop.id,
                'listing_state': prop.listing_state,
                'message': response_msg
            }, status=status_code)

    except Exception as e:
        logger.error(f"CRM Property import failed for external_crm_id '{external_crm_id}': {e}", exc_info=True)
        return JsonResponse({
            'success': False,
            'external_crm_id': external_crm_id,
            'error': f"Internal server error processing CRM property: {str(e)}"
        }, status=500)
