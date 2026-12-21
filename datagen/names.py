"""Name pools for the generator.

Pupils get a random first name, an optional middle name and a surname drawn
independently from these lists, so no generated pupil corresponds to a real
child. Academy names are built from syllables, so they are invented too.
"""

FIRST_NAMES = [
    "Grace", "Joseph", "Brian", "Esther", "Daniel", "Mercy", "Ivan", "Patience", "Ronald",
    "Sharon", "Isaac", "Faith", "Moses", "Joan", "Emmanuel", "Prossy", "Samuel", "Ruth",
    "Allan", "Doreen", "Hassan", "Aisha", "Kenneth", "Juliet", "Peter", "Rebecca", "Denis",
    "Agnes", "Collins", "Winnie", "Ibrahim", "Fatuma", "Joshua", "Martha", "Henry",
    "Christine", "Solomon", "Gloria", "Paul", "Annet", "Mark", "Sarah", "John", "Mary",
    "David", "Diana", "Abdul", "Zainab", "Robert", "Lillian", "Timothy", "Brenda", "Edwin",
    "Florence", "Hillary", "Phiona", "Alex", "Shamim", "Andrew", "Rose", "Trevor", "Hope",
    "Elijah", "Blessing", "Gideon", "Precious", "Ezra", "Mariam", "Jonah", "Naomi",
]

SURNAMES = [
    "Okello", "Namukasa", "Mugisha", "Nakato", "Ssemwanga", "Achieng", "Tumusiime",
    "Nabirye", "Kato", "Apio", "Byaruhanga", "Nansubuga", "Wasswa", "Atim", "Mukasa",
    "Akello", "Ochieng", "Namutebi", "Kizza", "Auma", "Musoke", "Nakimuli", "Turyahikayo",
    "Adong", "Lubega", "Babirye", "Opio", "Nalwoga", "Kiggundu", "Amongi", "Ssali",
    "Nakawunde", "Kyomuhendo", "Ogwang", "Nambi", "Asiimwe", "Lwanga", "Akot", "Bwambale",
    "Nagawa", "Mutebi", "Akankwasa", "Ojok", "Nankya", "Kasozi", "Aciro", "Tugume", "Namata",
]

# Syllables for invented place names.
ONSETS = ["k", "m", "n", "ny", "b", "bw", "l", "s", "t", "g", "mp", "nk", "w", "r", "ky", "nd", "ng", "d"]
VOWELS = ["a", "a", "i", "u", "o", "e"]
PLACE_SUFFIXES = ["Hill", "Central", "East", "West", "Lake", "Valley", "Junction", "Market", "Gardens"]
