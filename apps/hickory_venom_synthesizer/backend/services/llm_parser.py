import os
import json
from ollama import chat
from models.schemas import RealEstateOffer

class ContractParser:
    """
    Local, sovereign LLM Information Extraction pipeline using Ollama (Llama 3.1).
    Constrained in Sweetbrier: Uses strict JSON schema enforcement to map 
    natural language strictly to the RealEstateOffer Pydantic schema without API costs.
    """
    
    @staticmethod
    def parse_natural_language_to_offer(text: str) -> RealEstateOffer:
        schema = RealEstateOffer.model_json_schema()

        response = chat(
            model='llama3.1',
            messages=[
                {"role": "system", "content": (
                    "You are Hickory Venom, an expert real estate contractual synthesizer. "
                    "Extract the exact legal terms from the user's natural language input and return a JSON object matching the schema. "
                    "Rules: "
                    "(1) Always extract the exact property_address (e.g. '72 Brownell Bay'). "
                    "(2) Never fabricate or guess a numeric dollar price if no number is stated (e.g. 'Full price offer'): set purchase_price to 0.0 and add 'Full list price (exact amount TBD)' to special_clauses. "
                    "(3) Defaults when omitted: deposit_amount = 10000.0, closing_date = '30 Days from Acceptance', buyer_names = ['TBD']. "
                    "(4) If the user asks for standard contingencies (e.g. 'do the standard'), include Financing (5 days) and Home Inspection (5 days) in contingencies."
                )},
                {"role": "user", "content": text}
            ],
            format=schema,
            options={"temperature": 0.0}
        )

        # The content is a JSON string perfectly matching the schema
        raw_json = response.message.content
        return RealEstateOffer.model_validate_json(raw_json)
