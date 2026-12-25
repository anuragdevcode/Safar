"""Geocoding (Open-Meteo + Nominatim), global IATA hubs, Indian rail codes, FX, and cost tiers."""

import math
import re
from urllib.parse import urlparse

from .base import ServiceProvider, fetch_json, live_research_enabled, make_provenance

DEFAULT_IMAGE = "/images/destination-default.svg"

CITY_ALIASES: dict[str, str] = {
    "bombay": "mumbai",
    "bangalore": "bengaluru",
    "calcutta": "kolkata",
    "madras": "chennai",
    "pondicherry": "puducherry",
    "pondy": "puducherry",
    "banaras": "varanasi",
    "benaras": "varanasi",
    "trivandrum": "thiruvananthapuram",
    "cochin": "kochi",
    "mysore": "mysuru",
    "alleppey": "alappuzha",
    "mangalore": "mangaluru",
    "nyc": "new york",
    "la": "los angeles",
    "sf": "san francisco",
    "spiti": "spiti valley",
    "ladakh": "leh",
    "andaman": "port blair",
    "andamans": "port blair",
}

# Curated coordinates for disambiguation (e.g. Manali HP vs Manali TN) & offline fallback.
# Tuple: (lat, lng, region, country, country_code, timezone)
KNOWN_CITIES: dict[str, tuple[float, float, str, str, str, str]] = {
    "delhi": (28.6692, 77.2295, "Delhi", "India", "IN", "Asia/Kolkata"),
    "new delhi": (28.6139, 77.2090, "Delhi", "India", "IN", "Asia/Kolkata"),
    "mumbai": (19.0760, 72.8777, "Maharashtra", "India", "IN", "Asia/Kolkata"),
    "pune": (18.52, 73.8567, "Maharashtra", "India", "IN", "Asia/Kolkata"),
    "bengaluru": (12.9716, 77.5946, "Karnataka", "India", "IN", "Asia/Kolkata"),
    "hyderabad": (17.3850, 78.4867, "Telangana", "India", "IN", "Asia/Kolkata"),
    "kolkata": (22.5726, 88.3639, "West Bengal", "India", "IN", "Asia/Kolkata"),
    "chennai": (13.0827, 80.2707, "Tamil Nadu", "India", "IN", "Asia/Kolkata"),
    "ahmedabad": (23.0225, 72.5714, "Gujarat", "India", "IN", "Asia/Kolkata"),
    "chandigarh": (30.7333, 76.7794, "Chandigarh", "India", "IN", "Asia/Kolkata"),
    "dehradun": (30.3165, 78.0322, "Uttarakhand", "India", "IN", "Asia/Kolkata"),
    "haridwar": (29.9457, 78.1642, "Uttarakhand", "India", "IN", "Asia/Kolkata"),
    "rishikesh": (30.0869, 78.2676, "Uttarakhand", "India", "IN", "Asia/Kolkata"),
    "nainital": (29.3919, 79.4542, "Uttarakhand", "India", "IN", "Asia/Kolkata"),
    "mussoorie": (30.4598, 78.0644, "Uttarakhand", "India", "IN", "Asia/Kolkata"),
    "landour": (30.4590, 78.0975, "Uttarakhand", "India", "IN", "Asia/Kolkata"),
    "jaipur": (26.9124, 75.7873, "Rajasthan", "India", "IN", "Asia/Kolkata"),
    "udaipur": (24.5854, 73.7125, "Rajasthan", "India", "IN", "Asia/Kolkata"),
    "jodhpur": (26.2389, 73.0243, "Rajasthan", "India", "IN", "Asia/Kolkata"),
    "jaisalmer": (26.9157, 70.9083, "Rajasthan", "India", "IN", "Asia/Kolkata"),
    "pushkar": (26.4897, 74.5511, "Rajasthan", "India", "IN", "Asia/Kolkata"),
    "lucknow": (26.8467, 80.9462, "Uttar Pradesh", "India", "IN", "Asia/Kolkata"),
    "varanasi": (25.3176, 82.9739, "Uttar Pradesh", "India", "IN", "Asia/Kolkata"),
    "agra": (27.1767, 78.0081, "Uttar Pradesh", "India", "IN", "Asia/Kolkata"),
    "amritsar": (31.6340, 74.8723, "Punjab", "India", "IN", "Asia/Kolkata"),
    "kochi": (9.9312, 76.2673, "Kerala", "India", "IN", "Asia/Kolkata"),
    "munnar": (10.0889, 77.0595, "Kerala", "India", "IN", "Asia/Kolkata"),
    "alappuzha": (9.4981, 76.3388, "Kerala", "India", "IN", "Asia/Kolkata"),
    "wayanad": (11.6854, 76.1320, "Kerala", "India", "IN", "Asia/Kolkata"),
    "thiruvananthapuram": (8.5241, 76.9366, "Kerala", "India", "IN", "Asia/Kolkata"),
    "goa": (15.2993, 74.1240, "Goa", "India", "IN", "Asia/Kolkata"),
    "gokarna": (14.5479, 74.3188, "Karnataka", "India", "IN", "Asia/Kolkata"),
    "hampi": (15.3350, 76.4600, "Karnataka", "India", "IN", "Asia/Kolkata"),
    "coorg": (12.3375, 75.8069, "Karnataka", "India", "IN", "Asia/Kolkata"),
    "mysuru": (12.2958, 76.6394, "Karnataka", "India", "IN", "Asia/Kolkata"),
    "mangaluru": (12.9141, 74.8560, "Karnataka", "India", "IN", "Asia/Kolkata"),
    "ooty": (11.4102, 76.6950, "Tamil Nadu", "India", "IN", "Asia/Kolkata"),
    "kodaikanal": (10.2381, 77.4892, "Tamil Nadu", "India", "IN", "Asia/Kolkata"),
    "madurai": (9.9252, 78.1198, "Tamil Nadu", "India", "IN", "Asia/Kolkata"),
    "puducherry": (11.9416, 79.8083, "Puducherry", "India", "IN", "Asia/Kolkata"),
    "manali": (32.2396, 77.1887, "Himachal Pradesh", "India", "IN", "Asia/Kolkata"),
    "kasol": (32.0100, 77.3150, "Himachal Pradesh", "India", "IN", "Asia/Kolkata"),
    "shimla": (31.1048, 77.1734, "Himachal Pradesh", "India", "IN", "Asia/Kolkata"),
    "dharamshala": (32.2190, 76.3234, "Himachal Pradesh", "India", "IN", "Asia/Kolkata"),
    "spiti valley": (32.2461, 78.0349, "Himachal Pradesh", "India", "IN", "Asia/Kolkata"),
    "leh": (34.1526, 77.5771, "Ladakh", "India", "IN", "Asia/Kolkata"),
    "srinagar": (34.0837, 74.7973, "Jammu and Kashmir", "India", "IN", "Asia/Kolkata"),
    "darjeeling": (27.0410, 88.2663, "West Bengal", "India", "IN", "Asia/Kolkata"),
    "gangtok": (27.3389, 88.6065, "Sikkim", "India", "IN", "Asia/Kolkata"),
    "shillong": (25.5788, 91.8933, "Meghalaya", "India", "IN", "Asia/Kolkata"),
    "guwahati": (26.1445, 91.7362, "Assam", "India", "IN", "Asia/Kolkata"),
    "tawang": (27.5860, 91.8594, "Arunachal Pradesh", "India", "IN", "Asia/Kolkata"),
    "khajuraho": (24.8318, 79.9199, "Madhya Pradesh", "India", "IN", "Asia/Kolkata"),
    "bhubaneswar": (20.2961, 85.8245, "Odisha", "India", "IN", "Asia/Kolkata"),
    "puri": (19.8135, 85.8312, "Odisha", "India", "IN", "Asia/Kolkata"),
    "port blair": (11.6234, 92.7265, "Andaman and Nicobar", "India", "IN", "Asia/Kolkata"),
    "paris": (48.8566, 2.3522, "Île-de-France", "France", "FR", "Europe/Paris"),
    "london": (51.5072, -0.1276, "England", "United Kingdom", "GB", "Europe/London"),
    "edinburgh": (55.9533, -3.1883, "Scotland", "United Kingdom", "GB", "Europe/London"),
    "dublin": (53.3498, -6.2603, "Leinster", "Ireland", "IE", "Europe/Dublin"),
    "dubai": (25.2048, 55.2708, "Dubai", "United Arab Emirates", "AE", "Asia/Dubai"),
    "abu dhabi": (24.4539, 54.3773, "Abu Dhabi", "United Arab Emirates", "AE", "Asia/Dubai"),
    "doha": (25.2854, 51.5310, "Doha", "Qatar", "QA", "Asia/Qatar"),
    "singapore": (1.3521, 103.8198, "Singapore", "Singapore", "SG", "Asia/Singapore"),
    "kuala lumpur": (3.1390, 101.6869, "Federal Territory", "Malaysia", "MY", "Asia/Kuala_Lumpur"),
    "penang": (5.4141, 100.3288, "Penang", "Malaysia", "MY", "Asia/Kuala_Lumpur"),
    "bangkok": (13.7563, 100.5018, "Bangkok", "Thailand", "TH", "Asia/Bangkok"),
    "phuket": (7.8804, 98.3923, "Phuket", "Thailand", "TH", "Asia/Bangkok"),
    "chiang mai": (18.7883, 98.9853, "Chiang Mai", "Thailand", "TH", "Asia/Bangkok"),
    "bali": (-8.4095, 115.1889, "Bali", "Indonesia", "ID", "Asia/Makassar"),
    "kyoto": (35.0116, 135.7681, "Kyoto", "Japan", "JP", "Asia/Tokyo"),
    "tokyo": (35.6762, 139.6503, "Kantō", "Japan", "JP", "Asia/Tokyo"),
    "osaka": (34.6937, 135.5023, "Osaka", "Japan", "JP", "Asia/Tokyo"),
    "sapporo": (43.0618, 141.3545, "Hokkaido", "Japan", "JP", "Asia/Tokyo"),
    "seoul": (37.5665, 126.9780, "Seoul", "South Korea", "KR", "Asia/Seoul"),
    "taipei": (25.0330, 121.5654, "Taipei", "Taiwan", "TW", "Asia/Taipei"),
    "hong kong": (22.3193, 114.1694, "Hong Kong", "Hong Kong", "HK", "Asia/Hong_Kong"),
    "hanoi": (21.0278, 105.8342, "Red River Delta", "Vietnam", "VN", "Asia/Ho_Chi_Minh"),
    "ho chi minh city": (10.8231, 106.6297, "Ho Chi Minh", "Vietnam", "VN", "Asia/Ho_Chi_Minh"),
    "da nang": (16.0544, 108.2022, "Da Nang", "Vietnam", "VN", "Asia/Ho_Chi_Minh"),
    "kathmandu": (27.7172, 85.3240, "Bagmati", "Nepal", "NP", "Asia/Kathmandu"),
    "colombo": (6.9271, 79.8612, "Western", "Sri Lanka", "LK", "Asia/Colombo"),
    "male": (4.1755, 73.5093, "Malé", "Maldives", "MV", "Indian/Maldives"),
    "new york": (40.7128, -74.0060, "New York", "United States", "US", "America/New_York"),
    "san francisco": (
        37.7749,
        -122.4194,
        "California",
        "United States",
        "US",
        "America/Los_Angeles",
    ),
    "los angeles": (34.0522, -118.2437, "California", "United States", "US", "America/Los_Angeles"),
    "chicago": (41.8781, -87.6298, "Illinois", "United States", "US", "America/Chicago"),
    "honolulu": (21.3069, -157.8583, "Hawaii", "United States", "US", "Pacific/Honolulu"),
    "toronto": (43.6532, -79.3832, "Ontario", "Canada", "CA", "America/Toronto"),
    "vancouver": (49.2827, -123.1207, "British Columbia", "Canada", "CA", "America/Vancouver"),
    "rome": (41.9028, 12.4964, "Lazio", "Italy", "IT", "Europe/Rome"),
    "venice": (45.4408, 12.3155, "Veneto", "Italy", "IT", "Europe/Rome"),
    "florence": (43.7696, 11.2558, "Tuscany", "Italy", "IT", "Europe/Rome"),
    "zurich": (47.3769, 8.5417, "Zurich", "Switzerland", "CH", "Europe/Zurich"),
    "prague": (50.0755, 14.4378, "Prague", "Czechia", "CZ", "Europe/Prague"),
    "vienna": (48.2082, 16.3738, "Vienna", "Austria", "AT", "Europe/Vienna"),
    "amsterdam": (52.3676, 4.9041, "North Holland", "Netherlands", "NL", "Europe/Amsterdam"),
    "barcelona": (41.3874, 2.1686, "Catalonia", "Spain", "ES", "Europe/Madrid"),
    "lisbon": (38.7223, -9.1393, "Lisbon", "Portugal", "PT", "Europe/Lisbon"),
    "athens": (37.9838, 23.7275, "Attica", "Greece", "GR", "Europe/Athens"),
    "santorini": (36.3932, 25.4615, "South Aegean", "Greece", "GR", "Europe/Athens"),
    "reykjavik": (64.1466, -21.9426, "Capital Region", "Iceland", "IS", "Atlantic/Reykjavik"),
    "istanbul": (41.0082, 28.9784, "Istanbul", "Turkey", "TR", "Europe/Istanbul"),
    "cairo": (30.0444, 31.2357, "Cairo", "Egypt", "EG", "Africa/Cairo"),
    "marrakech": (31.6295, -7.9811, "Marrakesh-Safi", "Morocco", "MA", "Africa/Casablanca"),
    "cape town": (-33.9249, 18.4241, "Western Cape", "South Africa", "ZA", "Africa/Johannesburg"),
    "nairobi": (-1.2921, 36.8219, "Nairobi", "Kenya", "KE", "Africa/Nairobi"),
    "sydney": (-33.8688, 151.2093, "New South Wales", "Australia", "AU", "Australia/Sydney"),
    "queenstown": (-45.0312, 168.6626, "Otago", "New Zealand", "NZ", "Pacific/Auckland"),
    "rio de janeiro": (-22.9068, -43.1729, "Rio de Janeiro", "Brazil", "BR", "America/Sao_Paulo"),
    "buenos aires": (
        -34.6037,
        -58.3816,
        "Buenos Aires",
        "Argentina",
        "AR",
        "America/Argentina/Buenos_Aires",
    ),
}

COUNTRY_NAME_TO_CODE: dict[str, str] = {
    entry[3].lower(): entry[4] for entry in KNOWN_CITIES.values()
}
COUNTRY_NAME_TO_CODE.update(
    {
        "uk": "GB",
        "united kingdom": "GB",
        "usa": "US",
        "united states of america": "US",
        "uae": "AE",
        "russia": "RU",
        "south korea": "KR",
        "vietnam": "VN",
        "czech republic": "CZ",
        "türkiye": "TR",
        "germany": "DE",
        "belgium": "BE",
        "denmark": "DK",
        "norway": "NO",
        "sweden": "SE",
        "finland": "FI",
        "poland": "PL",
        "hungary": "HU",
        "croatia": "HR",
        "mexico": "MX",
        "peru": "PE",
        "chile": "CL",
        "colombia": "CO",
        "philippines": "PH",
        "cambodia": "KH",
        "china": "CN",
        "oman": "OM",
        "kuwait": "KW",
        "bahrain": "BH",
        "jordan": "JO",
        "mauritius": "MU",
        "seychelles": "SC",
        "tanzania": "TZ",
        "bangladesh": "BD",
        "bhutan": "BT",
    }
)

# Major Indian Railways junction codes for live rail API lookup and accurate ticket hubs.
INDIA_STATION_CODES: dict[str, str] = {
    "delhi": "NDLS",
    "new delhi": "NDLS",
    "mumbai": "MMCT",
    "pune": "PUNE",
    "bengaluru": "SBC",
    "hyderabad": "SC",
    "kolkata": "HWH",
    "chennai": "MAS",
    "ahmedabad": "ADI",
    "chandigarh": "CDG",
    "dehradun": "DDN",
    "haridwar": "HW",
    "rishikesh": "YNRK",
    "kathgodam": "KGM",
    "nainital": "KGM",
    "jaipur": "JP",
    "udaipur": "UDZ",
    "jodhpur": "JU",
    "jaisalmer": "JSM",
    "ajmer": "AII",
    "pushkar": "AII",
    "varanasi": "BSB",
    "lucknow": "LKO",
    "agra": "AGC",
    "kanpur": "CNB",
    "prayagraj": "PRYJ",
    "amritsar": "ASR",
    "jammu": "JAT",
    "pathankot": "PTK",
    "dharamshala": "PTK",
    "kalka": "KLK",
    "shimla": "SML",
    "kochi": "ERS",
    "alappuzha": "ALLP",
    "kottayam": "KTYM",
    "thiruvananthapuram": "TVC",
    "goa": "MAO",
    "madgaon": "MAO",
    "gokarna": "GOK",
    "hampi": "HPT",
    "hospet": "HPT",
    "mysuru": "MYS",
    "mangaluru": "MAJN",
    "coimbatore": "CBE",
    "madurai": "MDU",
    "ooty": "UAM",
    "kodaikanal": "KQN",
    "indore": "INDB",
    "bhopal": "BPL",
    "nagpur": "NGP",
    "patna": "PNBE",
    "ranchi": "RNC",
    "raipur": "R",
    "bhubaneswar": "BBS",
    "puri": "PURI",
    "visakhapatnam": "VSKP",
    "guwahati": "GHY",
    "new jalpaiguri": "NJP",
    "darjeeling": "NJP",
    "gangtok": "NJP",
    "surat": "ST",
    "vadodara": "BRC",
    "khajuraho": "KURJ",
}

# Nearest major IATA hub for live flight pricing queries (Duffel / SerpApi Google Flights).
AIRPORTS: list[tuple[str, str, float, float]] = [
    # India
    ("DEL", "Delhi IGI", 28.5562, 77.1000),
    ("BOM", "Mumbai CSMIA", 19.0896, 72.8656),
    ("BLR", "Bengaluru KIA", 13.1986, 77.7066),
    ("HYD", "Hyderabad RGIA", 17.2403, 78.4294),
    ("MAA", "Chennai MAA", 12.9941, 80.1709),
    ("CCU", "Kolkata CCU", 22.6547, 88.4467),
    ("PNQ", "Pune PNQ", 18.5822, 73.9197),
    ("AMD", "Ahmedabad AMD", 23.0772, 72.6347),
    ("GOI", "Goa Dabolim", 15.3808, 73.8314),
    ("GOX", "Goa Mopa", 15.7310, 73.8680),
    ("COK", "Kochi COK", 10.1520, 76.4019),
    ("CCJ", "Kozhikode CCJ", 11.1368, 75.9553),
    ("CNN", "Kannur CNN", 11.9186, 75.5472),
    ("TRV", "Thiruvananthapuram TRV", 8.4821, 76.9201),
    ("CJB", "Coimbatore CJB", 11.0300, 77.0434),
    ("IXM", "Madurai IXM", 9.8345, 78.0934),
    ("IXE", "Mangaluru IXE", 12.9613, 74.8901),
    ("MYQ", "Mysuru MYQ", 12.2300, 76.6556),
    ("HBX", "Hubballi HBX", 15.3617, 75.0849),
    ("VGA", "Vijayawada VGA", 16.5304, 80.7968),
    ("VTZ", "Visakhapatnam VTZ", 17.7212, 83.2245),
    ("JAI", "Jaipur JAI", 26.8242, 75.8122),
    ("UDR", "Udaipur UDR", 24.6177, 73.8961),
    ("JDH", "Jodhpur JDH", 26.2511, 73.0489),
    ("JSA", "Jaisalmer JSA", 26.8887, 70.8650),
    ("DED", "Dehradun DED", 30.1897, 78.1803),
    ("IXC", "Chandigarh IXC", 30.6735, 76.7885),
    ("KUU", "Kullu-Manali KUU", 31.8767, 77.1544),
    ("DHM", "Kangra Gaggal", 32.1651, 76.2634),
    ("SLV", "Shimla SLV", 31.0818, 77.0680),
    ("ATQ", "Amritsar ATQ", 31.7096, 74.7973),
    ("IXJ", "Jammu IXJ", 32.6891, 74.8374),
    ("SXR", "Srinagar SXR", 33.9871, 74.7743),
    ("IXL", "Leh IXL", 34.1359, 77.5465),
    ("VNS", "Varanasi VNS", 25.4524, 82.8593),
    ("LKO", "Lucknow LKO", 26.7606, 80.8893),
    ("AGR", "Agra AGR", 27.1558, 77.9609),
    ("IXD", "Prayagraj IXD", 25.4401, 81.7339),
    ("AYJ", "Ayodhya AYJ", 26.7484, 82.1506),
    ("IDR", "Indore IDR", 22.7217, 75.8011),
    ("BHO", "Bhopal BHO", 23.2875, 77.3374),
    ("NAG", "Nagpur NAG", 21.0922, 79.0472),
    ("STV", "Surat STV", 21.1141, 72.7418),
    ("BDQ", "Vadodara BDQ", 22.3362, 73.2263),
    ("IXU", "Aurangabad IXU", 19.8627, 75.3981),
    ("PAT", "Patna PAT", 25.5913, 85.0880),
    ("IXR", "Ranchi IXR", 23.3143, 85.3217),
    ("RPR", "Raipur RPR", 21.1804, 81.7388),
    ("BBI", "Bhubaneswar BBI", 20.2444, 85.8178),
    ("IXB", "Bagdogra IXB", 26.6812, 88.3286),
    ("GAU", "Guwahati GAU", 26.1061, 91.5859),
    ("SHL", "Shillong SHL", 25.7036, 91.9787),
    ("IMF", "Imphal IMF", 24.7600, 93.8967),
    ("IXZ", "Port Blair IXZ", 11.6412, 92.7297),
    ("HJR", "Khajuraho HJR", 24.8172, 79.9186),
    # South & West Asia / Middle East
    ("DXB", "Dubai DXB", 25.2532, 55.3657),
    ("AUH", "Abu Dhabi AUH", 24.4330, 54.6511),
    ("DOH", "Doha DOH", 25.2731, 51.6081),
    ("MCT", "Muscat MCT", 23.5933, 58.2844),
    ("KWI", "Kuwait KWI", 29.2266, 47.9689),
    ("KTM", "Kathmandu KTM", 27.6966, 85.3591),
    ("CMB", "Colombo CMB", 7.1808, 79.8841),
    ("MLE", "Malé MLE", 4.1918, 73.5291),
    ("DAC", "Dhaka DAC", 23.8433, 90.3978),
    # Southeast & East Asia
    ("SIN", "Singapore Changi", 1.3644, 103.9915),
    ("KUL", "Kuala Lumpur KUL", 2.7456, 101.7099),
    ("PEN", "Penang PEN", 5.2971, 100.2769),
    ("BKK", "Bangkok BKK", 13.6900, 100.7501),
    ("HKT", "Phuket HKT", 8.1132, 98.3169),
    ("CNX", "Chiang Mai CNX", 18.7668, 98.9626),
    ("DPS", "Bali Denpasar", -8.7482, 115.1672),
    ("CGK", "Jakarta CGK", -6.1256, 106.6559),
    ("HAN", "Hanoi Noi Bai", 21.2212, 105.8072),
    ("SGN", "Ho Chi Minh SGN", 10.8188, 106.6519),
    ("DAD", "Da Nang DAD", 16.0439, 108.1994),
    ("PNH", "Phnom Penh PNH", 11.5466, 104.8441),
    ("HKG", "Hong Kong HKG", 22.3080, 113.9185),
    ("TPE", "Taipei TPE", 25.0777, 121.2328),
    ("MNL", "Manila MNL", 14.5086, 121.0198),
    ("HND", "Tokyo Haneda", 35.5494, 139.7798),
    ("NRT", "Tokyo Narita", 35.7720, 140.3929),
    ("KIX", "Osaka Kansai", 34.4347, 135.2441),
    ("CTS", "Sapporo CTS", 42.7752, 141.6923),
    ("FUK", "Fukuoka FUK", 33.5859, 130.4511),
    ("ICN", "Seoul Incheon", 37.4602, 126.4407),
    ("PEK", "Beijing PEK", 40.0799, 116.6031),
    ("PVG", "Shanghai PVG", 31.1443, 121.8083),
    # Oceania
    ("SYD", "Sydney SYD", -33.9399, 151.1753),
    ("MEL", "Melbourne MEL", -37.6733, 144.8433),
    ("BNE", "Brisbane BNE", -27.3842, 153.1175),
    ("AKL", "Auckland AKL", -37.0082, 174.7850),
    ("ZQN", "Queenstown ZQN", -45.0211, 168.7392),
    # Europe
    ("LHR", "London Heathrow", 51.4700, -0.4543),
    ("LGW", "London Gatwick", 51.1537, -0.1821),
    ("MAN", "Manchester MAN", 53.3537, -2.2750),
    ("EDI", "Edinburgh EDI", 55.9500, -3.3725),
    ("DUB", "Dublin DUB", 53.4213, -6.2701),
    ("CDG", "Paris CDG", 49.0097, 2.5479),
    ("NCE", "Nice NCE", 43.6584, 7.2159),
    ("AMS", "Amsterdam AMS", 52.3105, 4.7683),
    ("BRU", "Brussels BRU", 50.9014, 4.4844),
    ("FRA", "Frankfurt FRA", 50.0379, 8.5622),
    ("MUC", "Munich MUC", 48.3538, 11.7861),
    ("BER", "Berlin BER", 52.3667, 13.5033),
    ("ZRH", "Zurich ZRH", 47.4647, 8.5492),
    ("GVA", "Geneva GVA", 46.2381, 6.1090),
    ("VIE", "Vienna VIE", 48.1103, 16.5697),
    ("PRG", "Prague PRG", 50.1008, 14.2600),
    ("BUD", "Budapest BUD", 47.4298, 19.2611),
    ("WAW", "Warsaw WAW", 52.1657, 20.9671),
    ("CPH", "Copenhagen CPH", 55.6180, 12.6508),
    ("OSL", "Oslo OSL", 60.1939, 11.1004),
    ("ARN", "Stockholm ARN", 59.6519, 17.9186),
    ("HEL", "Helsinki HEL", 60.3172, 24.9633),
    ("KEF", "Reykjavik KEF", 63.9850, -22.6056),
    ("LIS", "Lisbon LIS", 38.7742, -9.1342),
    ("OPO", "Porto OPO", 41.2481, -8.6814),
    ("MAD", "Madrid MAD", 40.4719, -3.5626),
    ("BCN", "Barcelona BCN", 41.2974, 2.0833),
    ("FCO", "Rome FCO", 41.8003, 12.2389),
    ("MXP", "Milan MXP", 45.6306, 8.7281),
    ("VCE", "Venice VCE", 45.5053, 12.3519),
    ("NAP", "Naples NAP", 40.8860, 14.2908),
    ("ATH", "Athens ATH", 37.9364, 23.9445),
    ("JTR", "Santorini JTR", 36.3992, 25.4793),
    ("IST", "Istanbul IST", 41.2753, 28.7519),
    # Africa
    ("CAI", "Cairo CAI", 30.1219, 31.4056),
    ("RAK", "Marrakech RAK", 31.6069, -8.0363),
    ("CPT", "Cape Town CPT", -33.9715, 18.6021),
    ("JNB", "Johannesburg JNB", -26.1367, 28.2411),
    ("NBO", "Nairobi NBO", -1.3192, 36.9278),
    ("ZNZ", "Zanzibar ZNZ", -6.2220, 39.2249),
    ("MRU", "Mauritius MRU", -20.4302, 57.6836),
    ("SEZ", "Seychelles SEZ", -4.6743, 55.5218),
    # Americas
    ("JFK", "New York JFK", 40.6413, -73.7781),
    ("EWR", "Newark EWR", 40.6895, -74.1745),
    ("BOS", "Boston BOS", 42.3656, -71.0096),
    ("IAD", "Washington Dulles", 38.9531, -77.4565),
    ("MIA", "Miami MIA", 25.7959, -80.2870),
    ("ORD", "Chicago ORD", 41.9742, -87.9073),
    ("DEN", "Denver DEN", 39.8561, -104.6737),
    ("LAS", "Las Vegas LAS", 36.0840, -115.1537),
    ("LAX", "Los Angeles LAX", 33.9416, -118.4085),
    ("SFO", "San Francisco SFO", 37.6213, -122.3790),
    ("SEA", "Seattle SEA", 47.4502, -122.3088),
    ("HNL", "Honolulu HNL", 21.3187, -157.9225),
    ("YYZ", "Toronto YYZ", 43.6777, -79.6248),
    ("YVR", "Vancouver YVR", 49.1967, -123.1815),
    ("MEX", "Mexico City MEX", 19.4363, -99.0721),
    ("CUN", "Cancún CUN", 21.0365, -86.8771),
    ("GRU", "São Paulo GRU", -23.4356, -46.4731),
    ("GIG", "Rio de Janeiro GIG", -22.8099, -43.2505),
    ("EZE", "Buenos Aires EZE", -34.8222, -58.5358),
    ("LIM", "Lima LIM", -12.0219, -77.1143),
]

# Approximate fallback FX rates into INR when Frankfurter API is offline.
# Never default unknown currencies to USD — return None from convert_to_inr() instead.
FALLBACK_FX_TO_INR: dict[str, float] = {
    "INR": 1.0,
    "USD": 85.0,
    "EUR": 92.0,
    "GBP": 108.0,
    "AED": 23.1,
    "SAR": 22.7,
    "QAR": 23.3,
    "OMR": 220.8,
    "KWD": 276.0,
    "SGD": 63.5,
    "THB": 2.45,
    "MYR": 19.2,
    "IDR": 0.0053,
    "VND": 0.0034,
    "PHP": 1.48,
    "JPY": 0.56,
    "KRW": 0.061,
    "CNY": 11.8,
    "HKD": 10.9,
    "TWD": 2.62,
    "NPR": 0.625,
    "LKR": 0.285,
    "BDT": 0.71,
    "CHF": 96.0,
    "AUD": 55.0,
    "NZD": 50.0,
    "CAD": 61.0,
    "TRY": 2.4,
    "ZAR": 4.7,
    "MXN": 4.3,
    "BRL": 14.5,
    "PLN": 21.5,
    "CZK": 3.65,
    "HUF": 0.23,
    "SEK": 7.9,
    "NOK": 7.8,
    "DKK": 12.3,
    "ISK": 0.61,
}

# Cost-of-living bands in INR for indicative estimates (when live quotes are absent).
_COST_TIER_BY_CODE: dict[str, str] = {
    "IN": "india",
    "NP": "budget_asia",
    "LK": "budget_asia",
    "VN": "budget_asia",
    "KH": "budget_asia",
    "ID": "budget_asia",
    "TH": "budget_asia",
    "MY": "budget_asia",
    "PH": "budget_asia",
    "BD": "budget_asia",
    "EG": "budget_asia",
    "MA": "mid_tier",
    "TR": "mid_tier",
    "PT": "mid_tier",
    "ES": "mid_tier",
    "GR": "mid_tier",
    "CZ": "mid_tier",
    "HU": "mid_tier",
    "PL": "mid_tier",
    "MX": "mid_tier",
    "BR": "mid_tier",
    "AR": "mid_tier",
    "ZA": "mid_tier",
    "KE": "mid_tier",
    "CN": "mid_tier",
    "TW": "mid_tier",
    "KR": "mid_tier",
    "AE": "mid_tier",
    "QA": "mid_tier",
    "MV": "high_cost",
    "SG": "high_cost",
    "HK": "high_cost",
    "JP": "high_cost",
    "AU": "high_cost",
    "NZ": "high_cost",
    "FR": "high_cost",
    "GB": "high_cost",
    "IE": "high_cost",
    "IT": "high_cost",
    "NL": "high_cost",
    "DE": "high_cost",
    "AT": "high_cost",
    "BE": "high_cost",
    "CH": "high_cost",
    "IS": "high_cost",
    "NO": "high_cost",
    "SE": "high_cost",
    "DK": "high_cost",
    "FI": "high_cost",
    "US": "high_cost",
    "CA": "high_cost",
}


def cost_tier(country_code: str | None = None, country: str = "") -> str:
    code = (country_code or resolve_country_code(country) or "").upper()
    return _COST_TIER_BY_CODE.get(code, "mid_tier")


def country_meal_rate(country_code: str | None = None, country: str = "") -> int:
    return {"india": 450, "budget_asia": 750, "mid_tier": 1400, "high_cost": 2600}[
        cost_tier(country_code, country)
    ]


def country_stay_rates(country_code: str | None = None, country: str = "") -> dict[str, int]:
    return {
        "india": {"hostel": 750, "guesthouse": 1650, "camp": 2300},
        "budget_asia": {"hostel": 950, "guesthouse": 2400, "camp": 3400},
        "mid_tier": {"hostel": 1900, "guesthouse": 4400, "camp": 6200},
        "high_cost": {"hostel": 3400, "guesthouse": 7600, "camp": 10500},
    }[cost_tier(country_code, country)]


def slugify(name: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-")
    return (value or "destination")[:80]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def coord_label(lat: float, lng: float) -> str:
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lng >= 0 else "W"
    return f"{abs(lat):.2f}° {ns}, {abs(lng):.2f}° {ew}"


def safe_image_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    if url.startswith("/"):
        return url
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url[:1000]
    return None


def resolve_country_code(country: str | None, existing: str | None = None) -> str | None:
    if existing and len(existing.strip()) == 2 and existing.strip().isalpha():
        return existing.strip().upper()
    if not country:
        return None
    return COUNTRY_NAME_TO_CODE.get(country.strip().lower())


def resolve_station_code(name: str | None) -> str | None:
    if not name:
        return None
    key = name.strip().lower()
    key = CITY_ALIASES.get(key, key)
    return INDIA_STATION_CODES.get(key)


def resolve_iata(lat: float, lng: float, max_km: float = 500.0) -> tuple[str, str] | None:
    """Return nearest major airport (IATA, name) within max_km."""
    best = min(
        ((haversine_km(lat, lng, alat, alng), code, name) for code, name, alat, alng in AIRPORTS),
        key=lambda row: row[0],
    )
    if best[0] <= max_km:
        return best[1], best[2]
    return None


async def convert_to_inr(amount: float, currency: str) -> tuple[float, float, str] | None:
    """Convert foreign currency into INR via Frankfurter API or verified table.

    Returns (amount_inr, fx_rate, source) or None if currency is unknown (never assumes 85x USD).
    """
    cur = currency.upper().strip()
    if not cur:
        return None
    if cur == "INR":
        return float(amount), 1.0, "identity"
    if live_research_enabled():
        try:
            data = await fetch_json(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": cur, "symbols": "INR"},
                http_timeout=4.0,
                ttl=43200,
            )
            rate = data.get("rates", {}).get("INR")
            if isinstance(rate, (int, float)) and rate > 0:
                return float(amount) * float(rate), float(rate), "frankfurter"
        except Exception:
            pass
    rate = FALLBACK_FX_TO_INR.get(cur)
    if rate is None:
        return None
    return float(amount) * rate, float(rate), "fallback_table"


async def fx_to_inr(amount: float, currency: str) -> float:
    """Strict wrapper around convert_to_inr that raises ValueError on unknown currencies."""
    converted = await convert_to_inr(amount, currency)
    if converted is None:
        raise ValueError(f"Unsupported FX currency: {currency}")
    return converted[0]


def lookup_known_city(query: str) -> dict | None:
    raw = query.lower().strip()
    key = CITY_ALIASES.get(raw, raw)
    entry = KNOWN_CITIES.get(key)
    if not entry:
        return None
    lat, lng, region, country, country_code, timezone = entry
    display = key.title()
    return {
        "id": slugify(key),
        "name": display,
        "region": region,
        "country": country,
        "countryCode": country_code,
        "coords": {"lat": lat, "lng": lng},
        "timezone": timezone,
        "source": "Built-in city index",
        "confidence": "estimated",
        "provenance": make_provenance(
            status="estimate",
            provider="Built-in city index",
            source="Safar built-in coordinates",
        ),
    }


_TOURIST_FEATURE_CODES = ("PPL", "ADM", "ISL", "MT", "LK", "RES", "PRK", "MNMT", "VAL", "PASS")


class OpenMeteoGeocoder(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="open-meteo-geocoding",
            label="Open-Meteo Geocoding",
            capability="geocode",
            tier="live_open",
            priority=10,
            requires_live=True,
            timeout_s=5.0,
        )

    async def query(self, *, query: str, **_) -> dict | None:
        clean = query.strip()
        if not clean:
            return None
        data = await fetch_json(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": clean, "count": 8, "language": "en", "format": "json"},
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        results = data.get("results") or []
        if not results:
            return None
        low = clean.lower()
        exact = [r for r in results if str(r.get("name", "")).lower() == low]
        # Accept famous low-pop or null-pop tourist towns/landmarks (Hampi, Spiti, Kasol, Landour).
        if exact:
            pool = exact
        else:
            pool = [
                r
                for r in results
                if low in str(r.get("name", "")).lower()
                and (
                    int(r.get("population") or 0) > 0
                    or str(r.get("feature_code") or "").startswith(_TOURIST_FEATURE_CODES)
                )
            ]
        if not pool:
            return None
        best = max(
            pool,
            key=lambda r: (
                str(r.get("name", "")).lower() == low,
                int(r.get("population") or 0),
                str(r.get("feature_code") or "").startswith(("PPLC", "PPLA", "PPL")),
            ),
        )
        lat, lng = float(best["latitude"]), float(best["longitude"])
        name = str(best.get("name") or clean.title())
        country = str(best.get("country") or "World")
        cc = resolve_country_code(country, best.get("country_code"))
        return {
            "id": slugify(name),
            "name": name,
            "region": str(best.get("admin1") or country),
            "country": country,
            "countryCode": cc,
            "coords": {"lat": lat, "lng": lng},
            "timezone": str(best.get("timezone") or "UTC"),
            "population": int(best.get("population") or 0),
            "source": self.label,
            "confidence": "verified",
            "provenance": make_provenance(
                status="open",
                provider="Open-Meteo",
                source=self.label,
            ),
        }


class NominatimGeocoder(ServiceProvider):
    """Zero-key OpenStreetMap Nominatim backup for tiny tourist villages, peaks, and landmarks."""

    def __init__(self) -> None:
        super().__init__(
            name="osm-nominatim",
            label="OpenStreetMap Nominatim",
            capability="geocode",
            tier="live_open",
            priority=20,
            requires_live=True,
            timeout_s=6.0,
        )

    async def query(self, *, query: str, **_) -> dict | None:
        clean = query.strip()
        if not clean:
            return None
        results = await fetch_json(
            "https://nominatim.openstreetmap.org/search",
            params={"q": clean, "format": "jsonv2", "limit": 3, "addressdetails": 1},
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        if not isinstance(results, list) or not results:
            return None
        best = results[0]
        addr = best.get("address") or {}
        lat, lng = float(best["lat"]), float(best["lon"])
        name = str(best.get("name") or clean.title())
        country = str(addr.get("country") or "World")
        cc = resolve_country_code(country, addr.get("country_code"))
        return {
            "id": slugify(name),
            "name": name,
            "region": str(addr.get("state") or addr.get("region") or country),
            "country": country,
            "countryCode": cc,
            "coords": {"lat": lat, "lng": lng},
            "timezone": "UTC",
            "source": self.label,
            "confidence": "verified",
            "provenance": make_provenance(
                status="open",
                provider="OSM Nominatim",
                source=self.label,
            ),
        }


class KnownCityGeocoder(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="known-city-index",
            label="Built-in city index",
            capability="geocode",
            tier="estimated",
            priority=90,
            requires_live=False,
        )

    async def query(self, *, query: str, **_) -> dict | None:
        return lookup_known_city(query)
