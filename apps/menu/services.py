from django.db.models import Q
from .models import MenuItem, Cuisines


def soft_delete_menu_item(menu_item: MenuItem) -> None:
    """
    Marks a menu item as deleted.
    """
    menu_item.is_deleted = True
    menu_item.save(update_fields=['is_deleted'])


def get_hero_page_items(search_query: str = ""):
    """
    Selects up to 3 active menu items, optionally filtered by search.
    """
    menu_items = MenuItem.objects.filter(is_deleted=False, is_available=True)
    if search_query:
        menu_items = menu_items.filter(
            Q(name__icontains=search_query) |
            Q(cuisine__icontains=search_query) |
            Q(diet_type__icontains=search_query)
        )
    return menu_items.order_by('-created_at')[:3]


def get_cuisines_list():
    """
    Returns list of distinct cuisine dicts: [{'code': ..., 'label': ...}]
    """
    cuisines = MenuItem.objects.values_list('cuisine', flat=True).distinct()
    cuisine_choices = dict(Cuisines.choices)
    return [{'code': code, 'label': cuisine_choices.get(code, code)} for code in cuisines]


def get_filtered_menu_items(
    search_query: str = "",
    cuisines: list = None,
    diet_type: list = None,
    goal_value: float = None,
    sort_by: str = ""
):
    """
    Selects menu items matching search, cuisine, diet type, budget goal, and sort order.
    """
    menu_items = MenuItem.objects.filter(is_deleted=False, is_available=True)

    if search_query:
        menu_items = menu_items.filter(
            Q(name__icontains=search_query) |
            Q(cuisine__icontains=search_query) |
            Q(diet_type__icontains=search_query)
        )

    if cuisines:
        cleaned = [c.strip().lower() for c in cuisines if c.strip()]
        if cleaned:
            menu_items = menu_items.filter(cuisine__iregex=r'(' + '|'.join(cleaned) + ')')

    if diet_type:
        cleaned_diet = [d.strip().lower() for d in diet_type if d.strip()]
        if cleaned_diet:
            menu_items = menu_items.filter(diet_type__iregex=r'(' + '|'.join(cleaned_diet) + ')')

    if goal_value is not None:
        menu_items = menu_items.filter(price__lte=goal_value)

    if sort_by == 'price_asc':
        menu_items = menu_items.order_by('price')
    elif sort_by == 'price_desc':
        menu_items = menu_items.order_by('-price')

    return menu_items


def get_dish_details_by_slug(slug: str):
    """
    Selects active dish details prefetching badges.
    """
    return MenuItem.objects.filter(
        slug=slug,
        is_deleted=False,
        is_available=True
    ).prefetch_related('badges').first()


def get_menu_item_by_identifier(slug=None, pk=None):
    """
    Finds a non-deleted menu item by pk or slug (with digit fallback).
    """
    if pk is not None:
        return MenuItem.objects.get(pk=pk, is_deleted=False)
    elif slug is not None:
        try:
            return MenuItem.objects.get(slug=slug, is_deleted=False)
        except MenuItem.DoesNotExist:
            if str(slug).isdigit():
                return MenuItem.objects.get(pk=int(slug), is_deleted=False)
            raise
    raise ValueError("Identifier is required")
