import re
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel
from services.llm_parser import ContractParser
from services.pdf_generator import generate_offer_pdf_bytes
from models.schemas import RealEstateOffer

app = FastAPI(title="Hickory Venom Synthesizer API")

# Allow Next.js frontend to communicate
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # For dev only
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class SynthesizeRequest(BaseModel):
    natural_language: str

@app.post("/api/synthesize", response_model=RealEstateOffer)
async def synthesize_contract(request: SynthesizeRequest):
    """
    Ingests natural language from the realtor and deterministicly parses it 
    into a structured, legally sound RealEstateOffer JSON object.
    """
    try:
        offer = ContractParser.parse_natural_language_to_offer(request.natural_language)
        return offer
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"LLM Error: {str(e)}")

@app.post("/api/export-pdf")
async def export_contract_pdf(offer: RealEstateOffer):
    """Render a synthesized RealEstateOffer as a downloadable PDF."""
    try:
        pdf_bytes = generate_offer_pdf_bytes(offer)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", offer.property_address).strip("_").lower() or "offer"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="offer_{slug}.pdf"'},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF Generation Error: {str(e)}")

@app.get("/api/health")
async def health_check():
    return {"status": "Omniscient Intelligence Engine is Online"}

# ==========================================
# RAINBOW.GIF COPPERLIST COMPILER
# ==========================================
from services.rainbow_compiler import generate_gradient_asm

class RainbowRequest(BaseModel):
    color_start: str
    color_end: str
    lines: int = 224

@app.post("/api/rainbow/compile")
async def compile_rainbow(request: RainbowRequest):
    asm_code = generate_gradient_asm(request.color_start, request.color_end, request.lines)
    return {"asm_code": asm_code}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
