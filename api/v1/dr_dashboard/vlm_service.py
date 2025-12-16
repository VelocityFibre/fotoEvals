"""
VLM Photo Evaluation Service

Uses Velo VLM (dr-verifier model) at Ollama endpoint for photo quality evaluation.

Environment Variables:
    VLM_API_URL: Ollama API URL (default: http://100.96.203.105:11435)
    VLM_MODEL: Model name (default: dr-verifier)
"""

import os
import base64
import asyncio
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime
import json

import httpx
from loguru import logger

# Load environment
from dotenv import load_dotenv
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# Configuration
VLM_API_URL = os.getenv("VLM_API_URL", "http://100.96.203.105:11435")
VLM_MODEL = os.getenv("VLM_MODEL", "dr-verifier")

# Step-specific evaluation prompts
STEP_PROMPTS = {
    1: """This is Step 1: House/Property Photo for a fiber installation.
Evaluate: Is the property clearly identifiable? Can you see the house number or address? Is the photo in focus?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    2: """This is Step 2: Cable from Pole photo for a fiber installation.
Evaluate: Is the aerial fiber drop cable visible? Is it properly attached to the utility pole? Any sagging issues?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    3: """This is Step 3: Cable Entry Outside photo for a fiber installation. THIS IS CRITICAL.
Evaluate: Is the cable entry point clearly visible? Is it properly sealed? Any weatherproofing issues?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    4: """This is Step 4: Cable Entry Inside photo for a fiber installation.
Evaluate: Is the internal cable routing visible? Is it neat and professional?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    5: """This is Step 5: Wall for Installation photo for a fiber installation.
Evaluate: Is the mounting bracket visible? Is there a power outlet nearby? Is the wall suitable for ONT mounting?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    6: """This is Step 6: ONT Back After Install photo for a fiber installation.
Evaluate: Are the fiber and power connections visible? Is the cabling neat? Any issues with the installation?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    7: """This is Step 7: Power Meter Reading photo for a fiber installation. THIS IS CRITICAL.
Evaluate: Can you read the power meter value? Is it -24dBm or better (higher is worse)? Is the display clear?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"], "power_reading": "value if visible"}""",

    8: """This is Step 8: ONT Barcode/Serial photo for a fiber installation. THIS IS CRITICAL.
Evaluate: Is the barcode/serial number visible and readable? Does it start with ALCL? Is the photo clear enough for OCR?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"], "serial": "value if visible"}""",

    9: """This is Step 9: UPS Serial Number photo for a fiber installation. THIS IS CRITICAL.
Evaluate: Is the UPS serial number visible? Is the photo clear enough to read the serial?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"], "ups_serial": "value if visible"}""",

    10: """This is Step 10: Final Installation photo for a fiber installation. THIS IS CRITICAL.
Evaluate: Is the complete installation visible? ONT, UPS, cabling all visible and neat? Professional quality?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",

    11: """This is Step 11: Green Lights photo for a fiber installation. THIS IS CRITICAL.
Evaluate: Are the ONT LEDs visible? Are the appropriate lights green (Power, PON, LAN)? Is the ONT operational?
Rate 1-10 and provide findings. Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}""",
}

DEFAULT_PROMPT = """This is a fiber installation verification photo.
Evaluate the image quality and relevance. What do you see? Rate 1-10.
Return JSON: {"score": N, "pass": true/false, "findings": ["list of observations"]}"""


async def evaluate_photo(image_path: str, step_number: int = 0, step_name: str = "") -> Dict[str, Any]:
    """
    Evaluate a single photo using the VLM.
    
    Args:
        image_path: Path to the image file
        step_number: Verification step number (1-11)
        step_name: Name of the step
        
    Returns:
        Dict with score, pass/fail, and findings
    """
    image_file = Path(image_path)
    if not image_file.exists():
        logger.error(f"Image not found: {image_path}")
        return {"score": 0, "pass": False, "findings": ["Image file not found"], "error": True}
    
    # Read and encode image
    try:
        with open(image_file, "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode()
    except Exception as e:
        logger.error(f"Failed to read image: {e}")
        return {"score": 0, "pass": False, "findings": [f"Failed to read image: {e}"], "error": True}
    
    # Get appropriate prompt
    prompt = STEP_PROMPTS.get(step_number, DEFAULT_PROMPT)
    
    # Call VLM API
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{VLM_API_URL}/api/chat",
                json={
                    "model": VLM_MODEL,
                    "messages": [{
                        "role": "user",
                        "content": prompt,
                        "images": [image_b64]
                    }],
                    "stream": False
                }
            )
            
            if response.status_code != 200:
                logger.error(f"VLM API error: {response.status_code}")
                return {"score": 0, "pass": False, "findings": [f"VLM API error: {response.status_code}"], "error": True}
            
            result = response.json()
            content = result.get("message", {}).get("content", "")
            
            # Try to parse JSON from response
            parsed = parse_vlm_response(content)
            parsed["raw_response"] = content[:500]  # Keep first 500 chars for debug
            parsed["step_number"] = step_number
            parsed["step_name"] = step_name
            parsed["evaluated_at"] = datetime.now().isoformat()
            
            return parsed
            
    except httpx.TimeoutException:
        logger.error("VLM API timeout")
        return {"score": 0, "pass": False, "findings": ["VLM API timeout"], "error": True}
    except Exception as e:
        logger.error(f"VLM evaluation error: {e}")
        return {"score": 0, "pass": False, "findings": [str(e)], "error": True}


def parse_vlm_response(content: str) -> Dict[str, Any]:
    """Parse VLM response into structured format."""
    # Try to find JSON in response
    try:
        # Look for JSON block
        if "{" in content and "}" in content:
            start = content.find("{")
            end = content.rfind("}") + 1
            json_str = content[start:end]
            data = json.loads(json_str)
            
            return {
                "score": data.get("score", 0),
                "pass": data.get("pass", False),
                "findings": data.get("findings", []),
                "power_reading": data.get("power_reading"),
                "serial": data.get("serial"),
                "ups_serial": data.get("ups_serial"),
            }
    except json.JSONDecodeError:
        pass
    
    # Fallback: extract score from text
    score = 0
    findings = []
    
    # Look for rating patterns
    import re
    score_match = re.search(r"(\d+)\s*/\s*10", content)
    if score_match:
        score = int(score_match.group(1))
    
    # Extract quality assessment
    if "good" in content.lower() or "excellent" in content.lower():
        findings.append("Image quality assessed as good")
    if "poor" in content.lower() or "blurry" in content.lower():
        findings.append("Image quality issues detected")
    if "requirements met" in content.lower():
        findings.append("Requirements appear to be met")
    
    return {
        "score": score,
        "pass": score >= 7,
        "findings": findings if findings else [content[:200]],
    }


async def evaluate_session(dr_number: str, photos: List[Dict]) -> Dict[str, Any]:
    """
    Evaluate all photos for a DR session.
    
    Args:
        dr_number: DR number
        photos: List of photo dicts with path and step_number
        
    Returns:
        Dict with overall results and per-step evaluations
    """
    results = {
        "dr_number": dr_number,
        "evaluated_at": datetime.now().isoformat(),
        "total_photos": len(photos),
        "step_results": {},
        "overall_score": 0,
        "overall_pass": False,
        "critical_failures": [],
    }
    
    critical_steps = [3, 7, 8, 9, 10, 11]  # Critical verification steps
    scores = []
    
    for photo in photos:
        step_num = photo.get("step_number", 0)
        if step_num == 0:
            continue
            
        # Get or build image path
        image_path = photo.get("path", "")
        if image_path.startswith("/api/"):
            # Convert API path to file path
            filename = photo.get("filename", "")
            image_path = str(PROJECT_ROOT / "data" / "dr_photos" / dr_number / filename)
        
        logger.info(f"Evaluating {dr_number} step {step_num}: {photo.get('filename')}")
        
        eval_result = await evaluate_photo(
            image_path=image_path,
            step_number=step_num,
            step_name=photo.get("step_name", f"Step {step_num}")
        )
        
        # Store result by step
        if step_num not in results["step_results"]:
            results["step_results"][step_num] = []
        results["step_results"][step_num].append(eval_result)
        
        scores.append(eval_result.get("score", 0))
        
        # Track critical failures
        if step_num in critical_steps and not eval_result.get("pass", False):
            results["critical_failures"].append({
                "step": step_num,
                "score": eval_result.get("score", 0),
                "findings": eval_result.get("findings", [])
            })
    
    # Calculate overall
    if scores:
        results["overall_score"] = sum(scores) / len(scores)
        results["overall_pass"] = results["overall_score"] >= 7 and len(results["critical_failures"]) == 0
    
    return results


async def quick_evaluate(image_path: str, prompt: str = None) -> str:
    """
    Quick evaluation with custom prompt.
    
    Args:
        image_path: Path to image
        prompt: Custom prompt (optional)
        
    Returns:
        VLM response text
    """
    image_file = Path(image_path)
    if not image_file.exists():
        return "Error: Image not found"
    
    with open(image_file, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()
    
    if not prompt:
        prompt = "Describe this fiber installation photo. What do you see?"
    
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{VLM_API_URL}/api/chat",
                json={
                    "model": VLM_MODEL,
                    "messages": [{
                        "role": "user",
                        "content": prompt,
                        "images": [image_b64]
                    }],
                    "stream": False
                }
            )
            
            result = response.json()
            return result.get("message", {}).get("content", "No response")
    except Exception as e:
        return f"Error: {e}"
