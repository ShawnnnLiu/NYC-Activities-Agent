FALLBACK_CATEGORY = "other"

NYC_PARKS_CATEGORIES = {
    "Fitness": "fitness",
    "Exercise Classes": "fitness",
    "Shape Up NYC": "fitness",
    "Outdoor Fitness": "fitness",
    "Running/Jogging": "fitness",
    "Walking": "fitness",
    "Yoga & Pilates Classes": "fitness",
    "Strength Training/Weightlifting": "fitness",
    "Dance": "fitness",
    "Dance Classes": "fitness",
    "Sports": "sports",
    "Basketball/Netball": "sports",
    "Art": "art",
    "Arts & Crafts": "art",
    "Theater": "theater",
    "Film": "film",
    "History": "tour_talk",
    "Tours": "tour_talk",
    "Education": "tour_talk",
    "Workshops": "tour_talk",
    "STEM Classes": "tour_talk",
    "Open House New York": "tour_talk",
    "Nature": "outdoors",
    "Urban Park Rangers": "outdoors",
    "Birding": "outdoors",
    "Wildlife": "outdoors",
    "Hiking": "outdoors",
    "Gardening": "outdoors",
    "Waterfront": "outdoors",
    "Fishing": "outdoors",
    "Volunteer": "outdoors",
    "It's My Park": "outdoors",
    "Best for Kids": "family",
    "Food": "market_food",
    "Festivals": "festival",
    "Thanksgiving": "festival",
    "Winter Holidays": "festival",
}

NYC_PERMITTED_EVENTS_CATEGORIES = {
    "Farmers Market": "market_food",
    "Plaza Event": "festival",
    "Plaza Partner Event": "festival",
    "Open Street Partner Event": "festival",
    "Parade": "festival",
    "Block Party": "festival",
}

WIKIVOYAGE_CATEGORIES = {
    "Museums": "museum",
    "Museums and galleries": "museum",
    "Metropolitan Museum of Art": "museum",
    "Parks": "outdoors",
    "Parks and gardens": "outdoors",
    "Parks and squares": "outdoors",
    "Parks and recreation": "outdoors",
    "Parks and walks": "outdoors",
    "Great Lawn": "outdoors",
    "The Reservoir": "outdoors",
    "Playgrounds": "family",
    "Amusement parks": "family",
    "Performances": "theater",
    "Performing arts": "theater",
    "Live theater and dance": "theater",
    "Theater": "theater",
    "Concerts": "music",
    "Music": "music",
    "Music clubs": "music",
    "Nightclubs": "nightlife",
    "Film": "film",
    "Cinemas": "film",
    "Improv & sketch comedy": "comedy",
    "Sports": "sports",
    "Sightseeing": "tour_talk",
}

# Curated rows already use the fixed category list.
CURATED_CATEGORIES = {
    category: category
    for category in [
        "museum", "art", "music", "theater", "comedy", "film", "outdoors", "tour_talk",
        "market_food", "family", "fitness", "sports", "festival", "nightlife", "other",
    ]
}

CATEGORIES_BY_SOURCE = {
    "curated": CURATED_CATEGORIES,
    "nyc_parks": NYC_PARKS_CATEGORIES,
    "nyc_permitted_events": NYC_PERMITTED_EVENTS_CATEGORIES,
    "wikivoyage": WIKIVOYAGE_CATEGORIES,
}


def source_labels(record):
    labels = []
    if record.category_hint:
        labels.append(record.category_hint)
    for tag in record.tags:
        if tag not in labels:
            labels.append(tag)
    return labels


def map_category(record):
    table = CATEGORIES_BY_SOURCE[record.source]
    for label in source_labels(record):
        category = table.get(label)
        if category is not None:
            return category
    return FALLBACK_CATEGORY

