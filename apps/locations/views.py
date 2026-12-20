from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from apps.locations.models import Country, State, District, City, Locality, SubLocality

def api_states_list(request):
    states = list(State.objects.filter(is_active=True).order_by('name').values('id', 'name', 'state_code', 'lgd_code'))
    return JsonResponse({'states': states, 'results': states}, safe=False)

def api_districts_list(request):
    state_id = request.GET.get('state_id') or request.GET.get('state')
    qs = District.objects.filter(is_active=True).select_related('state').order_by('name')
    if state_id:
        if str(state_id).isdigit():
            qs = qs.filter(state_id=int(state_id))
        else:
            qs = qs.filter(state__name__iexact=state_id)
    data = list(qs.values('id', 'name', 'state_id', 'lgd_code'))
    return JsonResponse({'districts': data, 'results': data}, safe=False)

def api_districts_by_state_id(request, state_id):
    if str(state_id).isdigit():
        state = get_object_or_404(State, id=int(state_id))
    else:
        state = get_object_or_404(State, name__iexact=state_id)
    districts = list(
        District.objects.filter(state=state, is_active=True)
        .order_by('name')
        .values('id', 'name', 'lgd_code')
    )
    return JsonResponse({
        'state': state.name,
        'state_id': state.id,
        'districts': districts,
        'results': districts,
    })

def api_cities_list(request):
    district_id = request.GET.get('district_id')
    state_id = request.GET.get('state_id') or request.GET.get('state')
    qs = City.objects.filter(is_active=True).order_by('name')
    if district_id:
        qs = qs.filter(district_id=district_id)
    elif state_id:
        if str(state_id).isdigit():
            qs = qs.filter(state_id=int(state_id))
        else:
            qs = qs.filter(state__name__iexact=state_id.strip())

    data = list(qs.values('id', 'name', 'district_id', 'state_id', 'city_type', 'slug', 'is_popular'))

    if state_id:
        state_obj = None
        if str(state_id).isdigit():
            state_obj = State.objects.filter(id=int(state_id)).first()
        else:
            state_obj = State.objects.filter(name__iexact=state_id.strip()).first()

        if state_obj:
            existing_names = {c['name'].strip().lower() for c in data}
            districts = District.objects.filter(state=state_obj, is_active=True).order_by('name')
            for dist in districts:
                if dist.name.strip().lower() not in existing_names:
                    data.append({
                        'id': f"dist_{dist.id}",
                        'name': dist.name,
                        'district_id': dist.id,
                        'state_id': state_obj.id,
                        'city_type': 'District',
                        'slug': dist.name.lower().replace(' ', '-'),
                        'is_popular': False
                    })
                    existing_names.add(dist.name.strip().lower())

            data.sort(key=lambda x: x['name'])

    return JsonResponse({'cities': data, 'results': data}, safe=False)

def api_localities_list(request):
    city_id = request.GET.get('city_id')
    district_id = request.GET.get('district_id')
    state_id = request.GET.get('state_id') or request.GET.get('state')
    qs = Locality.objects.filter(is_active=True).order_by('name')
    if city_id:
        qs = qs.filter(city_id=city_id)
    elif district_id:
        qs = qs.filter(city__district_id=district_id)
    elif state_id:
        if str(state_id).isdigit():
            qs = qs.filter(city__state_id=int(state_id))
        else:
            qs = qs.filter(city__state__name__iexact=state_id)
    data = list(qs.values('id', 'name', 'city_id', 'pincode', 'slug'))

    if not data:
        if district_id:
            district_obj = District.objects.filter(id=district_id).select_related('state').first()
            if district_obj:
                city_obj = City.objects.filter(district=district_obj, is_active=True).first()
                if not city_obj:
                    city_obj, _ = City.objects.get_or_create(
                        name=district_obj.name,
                        state=district_obj.state,
                        defaults={
                            'district': district_obj,
                            'slug': slugify(f"{district_obj.name}-city"),
                            'city_type': 'District Headquarters',
                            'is_active': True
                        }
                    )
                default_loc_names = [f"{district_obj.name} Central", f"{district_obj.name} West", f"{district_obj.name} East"]
                for loc_name in default_loc_names:
                    loc_slug = slugify(loc_name)
                    Locality.objects.get_or_create(
                        city=city_obj,
                        slug=loc_slug,
                        defaults={'name': loc_name, 'pincode': '400001', 'is_active': True}
                    )
                qs = Locality.objects.filter(city=city_obj, is_active=True).order_by('name')
                data = list(qs.values('id', 'name', 'city_id', 'pincode', 'slug'))
        elif city_id:
            city_obj = City.objects.filter(id=city_id).select_related('state', 'district').first()
            if city_obj:
                default_loc_names = [f"{city_obj.name} Central", f"{city_obj.name} West", f"{city_obj.name} East"]
                for loc_name in default_loc_names:
                    loc_slug = slugify(loc_name)
                    Locality.objects.get_or_create(
                        city=city_obj,
                        slug=loc_slug,
                        defaults={'name': loc_name, 'pincode': '400001', 'is_active': True}
                    )
                qs = Locality.objects.filter(city=city_obj, is_active=True).order_by('name')
                data = list(qs.values('id', 'name', 'city_id', 'pincode', 'slug'))
        elif state_id:
            state_obj = State.objects.filter(id=int(state_id)).first() if str(state_id).isdigit() else State.objects.filter(name__iexact=state_id).first()
            if state_obj:
                city_obj = City.objects.filter(state=state_obj, is_active=True).first()
                if not city_obj:
                    city_obj = City.objects.create(name=state_obj.name, state=state_obj, slug=slugify(f"{state_obj.name}-capital"), is_active=True)
                default_loc_names = [f"{state_obj.name} Central Area"]
                for loc_name in default_loc_names:
                    Locality.objects.get_or_create(city=city_obj, slug=slugify(loc_name), defaults={'name': loc_name, 'pincode': '400001', 'is_active': True})
                qs = Locality.objects.filter(city__state=state_obj, is_active=True).order_by('name')
                data = list(qs.values('id', 'name', 'city_id', 'pincode', 'slug'))

    return JsonResponse({'localities': data, 'results': data}, safe=False)

def api_sub_localities_list(request):
    locality_id = request.GET.get('locality_id')
    qs = SubLocality.objects.filter(is_active=True).order_by('name')
    if locality_id:
        if str(locality_id).isdigit():
            qs = qs.filter(locality_id=int(locality_id))
        else:
            qs = qs.filter(locality_id=locality_id)
    data = list(qs.values('id', 'name', 'locality_id', 'pincode', 'slug'))

    if not data and locality_id:
        locality_obj = Locality.objects.filter(id=locality_id).first() if str(locality_id).isdigit() else Locality.objects.filter(slug=str(locality_id)).first()
        if locality_obj:
            sub_names = [f"{locality_obj.name} Sector 1", f"{locality_obj.name} Sector 2"]
            for s_name in sub_names:
                SubLocality.objects.get_or_create(
                    locality=locality_obj,
                    slug=slugify(s_name),
                    defaults={'name': s_name, 'pincode': locality_obj.pincode or '400001', 'is_active': True}
                )
            qs = SubLocality.objects.filter(locality=locality_obj, is_active=True).order_by('name')
            data = list(qs.values('id', 'name', 'locality_id', 'pincode', 'slug'))

    return JsonResponse({'sub_localities': data, 'results': data}, safe=False)

def api_location_search(request):
    query = request.GET.get('q', '').strip()
    results = {'states': [], 'districts': [], 'cities': [], 'localities': []}
    if query and len(query) >= 2:
        states = State.objects.filter(name__icontains=query, is_active=True)[:5]
        results['states'] = list(states.values('id', 'name', 'state_code'))

        districts = District.objects.filter(name__icontains=query, is_active=True).select_related('state')[:10]
        results['districts'] = [{'id': d.id, 'name': d.name, 'state': d.state.name, 'state_id': d.state_id} for d in districts]

        cities = City.objects.filter(name__icontains=query, is_active=True).select_related('state', 'district')[:10]
        results['cities'] = [{'id': c.id, 'name': c.name, 'state': c.state.name, 'district': c.district.name if c.district else ''} for c in cities]

        localities = Locality.objects.filter(name__icontains=query, is_active=True).select_related('city', 'city__state')[:15]
        results['localities'] = [{'id': l.id, 'name': l.name, 'city': l.city.name, 'state': l.city.state.name} for l in localities]

    return JsonResponse(results)

def api_location_hierarchy(request):
    city_id = request.GET.get('city_id')
    locality_id = request.GET.get('locality_id')
    data = {}
    if city_id:
        city = get_object_or_404(City.objects.select_related('state', 'district'), id=city_id)
        data = {
            'city': {'id': city.id, 'name': city.name},
            'district': {'id': city.district.id, 'name': city.district.name} if city.district else None,
            'state': {'id': city.state.id, 'name': city.state.name, 'code': city.state.state_code},
        }
    elif locality_id:
        locality = get_object_or_404(Locality.objects.select_related('city', 'city__state', 'city__district'), id=locality_id)
        city = locality.city
        data = {
            'locality': {'id': locality.id, 'name': locality.name},
            'city': {'id': city.id, 'name': city.name},
            'district': {'id': city.district.id, 'name': city.district.name} if city.district else None,
            'state': {'id': city.state.id, 'name': city.state.name, 'code': city.state.state_code},
        }
    return JsonResponse(data)
