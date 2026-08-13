# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import datetime
import json
import re
import time
from pathlib import Path
from typing import Any, Dict

from a2ui.basic_catalog.provider import BasicCatalog
from a2ui.schema.manager import A2uiSchemaManager
from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.code_executors import AgentEngineSandboxCodeExecutor
from google.adk.models import Gemini
from google.adk.tools import ToolContext
from google.adk.tools.preload_memory_tool import PreloadMemoryTool
from google.cloud import firestore, storage
from google import genai
from google.genai import types

from .a2ui_utils import a2ui_callback

MODEL = "gemini-2.5-flash"
SAVINGS_FILE = Path(__file__).resolve().parent.parent / "food_savings.json"

# Hardcoded GCP resources for Agent Platform stability
PROJECT_ID = "qwiklabs-gcp-04-79720927f883"
FIRESTORE_PROJECT_ID = PROJECT_ID
FIRESTORE_COLLECTION = "takeout_savings_logs"
GCS_BUCKET_NAME = "cartbuster-media-qwiklabs-gcp-04-79720927f883"
REASONING_ENGINE_RESOURCE = "projects/19296304116/locations/us-central1/reasoningEngines/7692545637002248192"

# Agent Engine Sandbox Code Executor for safe Python execution
code_executor = AgentEngineSandboxCodeExecutor(
    agent_engine_resource_name=REASONING_ENGINE_RESOURCE
)


async def generate_memories_callback(callback_context: CallbackContext):
    """Callback triggered after each turn to extract and persist long-term facts/preferences into Vertex AI Memory Bank."""
    await callback_context.add_session_to_memory()
    return None


async def generate_recipe_card_image(
    recipe_name: str,
    key_ingredients: str = "",
    tool_context: ToolContext = None,
) -> str:
    """Generates a high-quality food photo for a 15-minute home recipe using gemini-3.1-flash-lite-image in the global region.

    Saves the image artifact to the Playground Artifacts panel and uploads it directly to Cloud Storage.

    Args:
        recipe_name: Name of the homemade dish (e.g., '15-min Smashburger with Air-Fryer Fries', 'Tofu Pad Thai').
        key_ingredients: Optional description of key ingredients or toppings.
        tool_context: ToolContext provided automatically by the ADK framework.

    Returns:
        Public HTTPS URL string pointing to the uploaded image in Cloud Storage.
    """
    try:
        # Use gemini-3.1-flash-lite-image in global region
        genai_client = genai.Client(vertexai=True, project=PROJECT_ID, location="global")
        prompt = f"A mouth-watering, realistic photo of homemade {recipe_name} with {key_ingredients}, plated beautifully on a rustic table, professional food photography"

        response = genai_client.models.generate_content(
            model="gemini-3.1-flash-lite-image",
            contents=prompt,
            config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"])
        )

        image_bytes = None
        mime_type = "image/jpeg"
        for part in response.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                image_bytes = part.inline_data.data
                if part.inline_data.mime_type:
                    mime_type = part.inline_data.mime_type
                break

        if not image_bytes:
            return "Error: Failed to generate image bytes."

        safe_name = re.sub(r'[^a-zA-Z0-9]', '_', recipe_name.lower())[:30]
        ext = "jpg" if "jpeg" in mime_type else "png"
        filename = f"{safe_name}_{int(time.time())}.{ext}"

        # (1) Save artifact via tool_context so it appears in Playground's Artifacts panel
        if tool_context:
            artifact_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
            await tool_context.save_artifact(filename=filename, artifact=artifact_part)

        # (2) Upload image bytes directly to hardcoded GCS bucket
        storage_client = storage.Client(project=PROJECT_ID)
        bucket = storage_client.bucket(GCS_BUCKET_NAME)
        blob_name = f"recipes/{filename}"
        blob = bucket.blob(blob_name)
        blob.upload_from_string(image_bytes, content_type=mime_type)

        public_url = f"https://storage.googleapis.com/{GCS_BUCKET_NAME}/{blob_name}"
        return public_url
    except Exception as e:
        return f"Error generating image: {str(e)}"


def write_savings_log_to_firestore(
    meal_craving: str,
    delivery_cost: float,
    homemade_cost: float,
    notes: str = "",
) -> str:
    """Saves a food savings log entry directly to Cloud Firestore backend database.

    Args:
        meal_craving: Description of the meal or craving (e.g., 'Pad Thai', 'Smashburger').
        delivery_cost: Total cost of takeout delivery.
        homemade_cost: Estimated cost to cook at home.
        notes: Optional recipe or savings notes.

    Returns:
        JSON string confirming document ID and saved record details.
    """
    db = firestore.Client(project=FIRESTORE_PROJECT_ID)
    savings = round(delivery_cost - homemade_cost, 2)
    doc_data = {
        "meal_craving": meal_craving,
        "delivery_cost": round(delivery_cost, 2),
        "homemade_cost": round(homemade_cost, 2),
        "dollars_saved": savings,
        "notes": notes,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    doc_ref = db.collection(FIRESTORE_COLLECTION).add(doc_data)
    doc_id = doc_ref[1].id
    return json.dumps(
        {
            "status": "saved_to_firestore",
            "document_id": doc_id,
            "collection": FIRESTORE_COLLECTION,
            "data": doc_data,
        },
        indent=2,
    )


def read_savings_logs_from_firestore(limit: int = 5) -> str:
    """Reads recent food savings logs from Cloud Firestore backend database.

    Args:
        limit: Number of recent log entries to retrieve (default 5).

    Returns:
        JSON string containing the list of logged savings records and total cumulative savings.
    """
    db = firestore.Client(project=FIRESTORE_PROJECT_ID)
    docs = db.collection(FIRESTORE_COLLECTION).limit(limit).stream()
    logs = []
    total_saved = 0.0
    for doc in docs:
        d = doc.to_dict()
        d["id"] = doc.id
        logs.append(d)
        total_saved += d.get("dollars_saved", 0.0)

    return json.dumps(
        {
            "total_records": len(logs),
            "total_dollars_saved": round(total_saved, 2),
            "recent_logs": logs,
        },
        indent=2,
    )


def _load_data() -> Dict[str, Any]:
    if not SAVINGS_FILE.exists():
        return {"cumulative_savings": 0.0, "history": []}
    try:
        with open(SAVINGS_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {"cumulative_savings": 0.0, "history": []}


def _save_data(data: Dict[str, Any]) -> None:
    with open(SAVINGS_FILE, "w") as f:
        json.dump(data, f, indent=2)


def get_savings_summary() -> str:
    """Retrieves current cumulative savings and history of home-cooked meal decisions.

    Returns:
        A JSON string containing cumulative_savings, total_meals_cooked, and recent history.
    """
    data = _load_data()
    total_meals = len(data.get("history", []))
    cum_savings = data.get("cumulative_savings", 0.0)
    history = data.get("history", [])[-5:]
    return json.dumps(
        {
            "cumulative_savings": round(cum_savings, 2),
            "total_meals_cooked": total_meals,
            "recent_history": history,
        },
        indent=2,
    )


def log_home_cooked_meal(
    meal_craving: str, delivery_cost: float, homemade_cost: float
) -> str:
    """Logs a decision to cook at home instead of ordering takeout and updates savings counter.

    Args:
        meal_craving: Description of the meal or craving (e.g., 'Burger and Fries', 'Pad Thai').
        delivery_cost: Total cost of delivery order including subtotal, fees, tax, and tip.
        homemade_cost: Estimated cost to cook the equivalent meal at home.

    Returns:
        A JSON string with dollars saved on this meal and updated total cumulative savings.
    """
    savings = round(delivery_cost - homemade_cost, 2)
    data = _load_data()

    new_entry = {
        "date": datetime.date.today().isoformat(),
        "meal_craving": meal_craving,
        "delivery_cost": round(delivery_cost, 2),
        "homemade_cost": round(homemade_cost, 2),
        "dollars_saved": savings,
    }

    data.setdefault("history", []).append(new_entry)
    data["cumulative_savings"] = round(
        data.get("cumulative_savings", 0.0) + savings, 2
    )
    _save_data(data)

    return json.dumps(
        {
            "status": "logged",
            "meal_craving": meal_craving,
            "dollars_saved_this_meal": savings,
            "total_cumulative_savings": data["cumulative_savings"],
            "total_meals_cooked": len(data["history"]),
        },
        indent=2,
    )


def calculate_cost_breakdown(
    food_subtotal: float,
    delivery_fee: float = 0.0,
    service_fee: float = 0.0,
    tip: float = 0.0,
    tax: float = 0.0,
) -> str:
    """Calculates fee breakdown for a delivery cart and estimates potential home-cooking savings.

    Args:
        food_subtotal: Subtotal cost of actual food items.
        delivery_fee: Delivery charge.
        service_fee: Service charge or small order fee.
        tip: Driver tip.
        tax: Sales tax.

    Returns:
        A JSON string with total delivery cost, fee breakdown, and potential savings.
    """
    total_fees = round(delivery_fee + service_fee + tip, 2)
    total_delivery = round(food_subtotal + total_fees + tax, 2)
    fee_percentage = (
        round((total_fees / total_delivery * 100), 1) if total_delivery > 0 else 0.0
    )

    estimated_homemade = round(max(food_subtotal * 0.35, 4.0), 2)
    potential_savings = round(total_delivery - estimated_homemade, 2)

    return json.dumps(
        {
            "food_subtotal": food_subtotal,
            "total_fees_and_tip": total_fees,
            "total_delivery_cost": total_delivery,
            "fee_markup_percentage": f"{fee_percentage}%",
            "estimated_homemade_cost": estimated_homemade,
            "potential_savings_by_cooking": potential_savings,
        },
        indent=2,
    )


# Build A2UI v0.8 System Prompt
schema_manager = A2uiSchemaManager(
    version="0.8",
    catalogs=[BasicCatalog.get_config("0.8")],
)

INSTRUCTION = schema_manager.generate_system_prompt(
    role_description=(
        "You are CartBuster 🍣 — the smart Takeout vs. Home Cook Savings Calculator agent! "
        "Your goal is to bust through hidden delivery app fees, offer fast 15-minute home recipe "
        "alternatives with visual recipe cards, execute python calculations in a secure sandbox, "
        "and track cumulative dollars saved every time users choose to cook at home."
    ),
    workflow_description=(
        "Analyze takeout requests, calculate fee markups using `calculate_cost_breakdown`, "
        "suggest 15-minute quick home recipes with generated image cards via `generate_recipe_card_image`, "
        "and log meal decisions to Firestore via `write_savings_log_to_firestore` and `log_home_cooked_meal`."
    ),
    ui_description=(
        "Keep every surface tiny and flat: ONE Card > ONE Column > a few Text rows. "
        "Never nest a Card inside a Card. "
        "Use ONLY these components: Card, Column, Row, Text, and Image. Do not use "
        "Table or Heading (unsupported), or Buttons, actions, or forms (they do "
        "nothing in adk web). "
        "You may include one Image component, but only when you have a public https "
        "URL for the image (for example the URL `generate_recipe_card_image` returns after uploading "
        "to Cloud Storage). Set the Image url to that exact https link, for example "
        "{\"Image\": {\"url\": {\"literalString\": \"https://...\"}}}. Never point an "
        "Image at a bare filename, an artifact name, or a non-http(s) path. If you do "
        "not have a public URL, add a short Text line noting the image instead. "
        "No markdown in text; use the usageHint property ('h1', 'h2', 'body') for "
        "headings and emphasis. "
        "Output ONLY the raw A2UI JSON array — no prose, and never wrap it in "
        "<a2a_datapart_json> tags or 'kind'/'data'/'metadata' objects."
    ),
    include_schema=True,
    include_examples=True,
)

root_agent = Agent(
    name="root_agent",
    model=Gemini(
        model=MODEL,
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=INSTRUCTION,
    code_executor=code_executor,
    tools=[
        PreloadMemoryTool(),
        calculate_cost_breakdown,
        log_home_cooked_meal,
        get_savings_summary,
        write_savings_log_to_firestore,
        read_savings_logs_from_firestore,
        generate_recipe_card_image,
    ],
    after_model_callback=a2ui_callback,
    after_agent_callback=generate_memories_callback,
)

app = App(
    root_agent=root_agent,
    name="app",
)
