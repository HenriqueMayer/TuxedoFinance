"""The categories that a bank or a short rule can suggest, by a key of this application.

An adapter translates the category of its service to one of ``KEYS``, so no
code of a service goes further. ``find`` says which category of the owner a key
is, by its name. The names are the ones of the sets in ``docs/categories/``.
Only ``create`` writes, when the owner approves a category that was proposed.
"""

import re
from typing import NamedTuple

from django.utils.translation import get_language

from ledger.categories import Category

EXPENSE, INCOME = "EXPENSE", "INCOME"
_ACCENTS = str.maketrans("áàâãéêíóôõúüç", "aaaaeeiooouuc")


class CategoryKey(NamedTuple):
    #: In English and in Portuguese, then the other names of the same category.
    names: tuple[str, ...]
    parent: str | None = None
    kind: str = EXPENSE


KEYS = {
    "salary": CategoryKey(("Salary", "Salário"), kind=INCOME),
    "freelance": CategoryKey(("Freelance", "Freela"), kind=INCOME),
    "investment-income": CategoryKey(("Investment income", "Rendimentos"), kind=INCOME),
    "refunds": CategoryKey(("Refunds", "Reembolsos"), kind=INCOME),
    "other-income": CategoryKey(("Other income", "Outras receitas"), kind=INCOME),
    "housing": CategoryKey(("Housing", "Moradia")),
    "rent": CategoryKey(("Rent", "Aluguel"), "housing"),
    "electricity": CategoryKey(("Electricity", "Energia"), "housing"),
    "water": CategoryKey(("Water", "Água"), "housing"),
    "internet": CategoryKey(("Internet",), "housing"),
    "phone": CategoryKey(("Phone", "Celular"), "housing"),
    "groceries": CategoryKey(("Groceries", "Mercado")),
    "dining": CategoryKey(("Food & Dining", "Alimentação")),
    "restaurants": CategoryKey(("Restaurants", "Restaurantes"), "dining"),
    "delivery": CategoryKey(("Delivery", "Lanches e delivery"), "dining"),
    "transportation": CategoryKey(("Transportation", "Transporte")),
    "fuel": CategoryKey(("Fuel", "Combustível"), "transportation"),
    "public-transport": CategoryKey(("Public transport", "Transporte público"), "transportation"),
    "ride-hailing": CategoryKey(("Ride-hailing", "Aplicativos de corrida"), "transportation"),
    "parking": CategoryKey(("Parking and tolls", "Estacionamento e pedágio"), "transportation"),
    "car-maintenance": CategoryKey(("Car maintenance", "Manutenção do carro"), "transportation"),
    "health": CategoryKey(("Health", "Saúde")),
    "pharmacy": CategoryKey(("Pharmacy", "Farmácia"), "health"),
    "doctor": CategoryKey(("Doctor visits", "Consultas"), "health"),
    "health-insurance": CategoryKey(("Health insurance", "Plano de saúde"), "health"),
    "education": CategoryKey(("Education", "Educação")),
    "courses": CategoryKey(("Courses", "Cursos"), "education"),
    "books": CategoryKey(("Books", "Livros"), "education"),
    "leisure": CategoryKey(("Hobbies & Entertainment", "Lazer", "Hobbies e entretenimento")),
    "streaming": CategoryKey(("Streaming",), "leisure"),
    "travel": CategoryKey(("Travel", "Viagens"), "leisure"),
    "subscriptions": CategoryKey(("Subscriptions", "Assinaturas")),
    "fitness": CategoryKey(("Fitness", "Academia e esporte", "Academia")),
    "personal-care": CategoryKey(("Personal care", "Cuidados pessoais")),
    "clothing": CategoryKey(("Clothing", "Vestuário")),
    "shopping": CategoryKey(("Shopping", "Compras")),
    "pets": CategoryKey(("Pets",)),
    "gifts": CategoryKey(("Gifts and donations", "Presentes e doações")),
    "insurance": CategoryKey(("Insurance", "Seguros")),
    "loans": CategoryKey(("Loans and interest", "Empréstimos e juros")),
    "taxes": CategoryKey(("Taxes and fees", "Impostos e taxas")),
    "income-tax": CategoryKey(("Income tax", "Imposto de renda"), "taxes"),
    "bank-fees": CategoryKey(("Bank fees", "Tarifas bancárias"), "taxes"),
}

#: What a bank can say of money that only moves. They are no category of spending.
CARD_PAYMENT, OWN_TRANSFER = "card-payment", "own-transfer"
MOVES = (CARD_PAYMENT, OWN_TRANSFER)

#: Whole words that say one thing only. They answer when the bank gives no category.
WORDS = {
    "supermercado": "groceries",
    "hortifruti": "groceries",
    "ifood": "delivery",
    "uber": "ride-hailing",
    "drogaria": "pharmacy",
    "farmacia": "pharmacy",
    "netflix": "streaming",
    "spotify": "streaming",
}


def _plain(text):
    return text.strip().casefold().translate(_ACCENTS)


def find(categories, key, kind):
    """Return the category of ``key`` in ``categories``, or the one of its parent, or None.

    ``kind`` is the direction of the money: a refund of a shop is not its spending.
    """
    by_name = {_plain(item.name): item for item in categories}
    while key and key not in MOVES:
        wanted = KEYS[key]
        if wanted.kind != kind:
            return None
        for name in wanted.names:
            found = by_name.get(_plain(name))
            if found is not None and found.transaction_type in (None, kind):
                return found
        key = wanted.parent
    return None


def names_of(key):
    """Return ``(name, name of the parent)`` of a key, in the language of the request."""
    place = 1 if (get_language() or "").startswith("pt") else 0

    def name(key):
        names = KEYS[key].names
        return names[min(place, len(names) - 1)]

    parent = KEYS[key].parent
    return name(key), name(parent) if parent else ""


def is_missing(categories, key, kind):
    """Return whether ``key`` can be a new category: no name of it is in use for something else."""
    if not key or key in MOVES or KEYS[key].kind != kind or find(categories, key, kind):
        return False
    used = {_plain(item.name) for item in categories}
    names = {*KEYS[key].names, *(KEYS[KEYS[key].parent].names if KEYS[key].parent else ())}
    return used.isdisjoint(_plain(name) for name in names)


def create(user, key, kind):
    """Return the category of ``key``, created with its parent when the owner has none.

    Return None when the owner uses a name of it for something else.
    """
    categories = {_plain(item.name): item for item in Category.objects.filter(user=user)}

    def own(key):
        """Return ``(the category with a name of the key, whether the names are free)``."""
        same = [categories[_plain(name)] for name in KEYS[key].names if _plain(name) in categories]
        fits = [item for item in same if item.transaction_type in (None, kind)]
        return (fits[0] if fits else None), not same

    found, is_free = own(key)
    if found or not is_free:
        return found
    name, parent_name = names_of(key)
    parent = None
    if parent_name:
        parent, is_free = own(KEYS[key].parent)
        if parent is None and not is_free:
            return None
        if parent is None:
            parent = Category.objects.create(user=user, name=parent_name, transaction_type=kind)
        elif parent.parent_category_id:
            return parent  # A category has one level above it.
    return Category.objects.create(
        user=user, name=name, transaction_type=kind, parent_category=parent
    )


def by_name(description):
    """Return the key that a word of ``description`` says, or an empty text."""
    words = re.findall(r"[a-z0-9]+", _plain(description))
    return next((WORDS[word] for word in words if word in WORDS), "")
