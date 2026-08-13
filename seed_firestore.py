#!/usr/bin/env python3
"""Seed script for CartBuster Firestore collection.

Hardcoded GCP Project ID: qwiklabs-gcp-04-79720927f883
"""

import datetime
from google.cloud import firestore

PROJECT_ID = "qwiklabs-gcp-04-79720927f883"
COLLECTION_NAME = "takeout_savings_logs"


def seed_firestore():
    print(f"Connecting to Firestore with hardcoded project ID: {PROJECT_ID}")
    db = firestore.Client(project=PROJECT_ID)
    collection_ref = db.collection(COLLECTION_NAME)

    sample_items = [
        {
            "meal_craving": "Pad Thai",
            "delivery_cost": 38.00,
            "homemade_cost": 6.50,
            "dollars_saved": 31.50,
            "notes": "Cooked 15-min tofu pad thai with peanut-free sauce",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        {
            "meal_craving": "Smashburger & Fries",
            "delivery_cost": 42.00,
            "homemade_cost": 8.75,
            "dollars_saved": 33.25,
            "notes": "Air-fryer crispy fries and double smash patty on brioche bun",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        {
            "meal_craving": "Pepperoni Pizza",
            "delivery_cost": 34.50,
            "homemade_cost": 5.00,
            "dollars_saved": 29.50,
            "notes": "Cast iron skillet crispy pizza with fresh basil",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
    ]

    print(f"Seeding items into collection '{COLLECTION_NAME}'...")
    for item in sample_items:
        doc_ref = collection_ref.add(item)
        print(f"  Added document ID: {doc_ref[1].id} for {item['meal_craving']}")

    print("Firestore seeding complete! ✅")


if __name__ == "__main__":
    seed_firestore()
