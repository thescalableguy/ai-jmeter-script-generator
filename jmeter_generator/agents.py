import json
import httpx
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from .har_parser import HTTPTransaction, HTTPRequest
from .correlator import CorrelationCandidate

class LLMClient:
    """Helper client to talk to local Ollama. Uses LangChain ChatOllama, falling back to direct httpx."""
    def __init__(self, model_name: str = "llama3:latest", base_url: str = "http://localhost:11434"):
        self.model_name = model_name
        self.base_url = base_url
        try:
            self.chat_model = ChatOllama(
                model=model_name,
                base_url=base_url,
                temperature=0.0,
                format="json"
            )
        except Exception:
            self.chat_model = None

    def _call_ollama_direct(self, prompt: str) -> str:
        """Fallback direct HTTP request to Ollama endpoint."""
        url = f"{self.base_url}/api/generate"
        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.0},
            "format": "json"
        }
        try:
            resp = httpx.post(url, json=payload, timeout=60.0)
            if resp.status_code == 200:
                return resp.json().get("response", "")
            raise RuntimeError(f"Ollama returned status code {resp.status_code}: {resp.text}")
        except Exception as e:
            raise RuntimeError(f"Failed to connect to local Ollama server at {self.base_url}: {str(e)}")

    def generate_json(self, prompt: str) -> Dict[str, Any]:
        """Invoke Ollama and return parsed JSON response."""
        response_text = ""
        if self.chat_model:
            try:
                response = self.chat_model.invoke(prompt)
                response_text = response.content
            except Exception:
                response_text = self._call_ollama_direct(prompt)
        else:
            response_text = self._call_ollama_direct(prompt)

        # Parse JSON
        try:
            # Clean up markdown code blocks if any
            clean_text = re.sub(r'```json\s*|\s*```', '', response_text).strip()
            return json.loads(clean_text)
        except Exception as e:
            # Fallback regex JSON extractor in case LLM prints conversational text
            match = re.search(r'\{.*\}', response_text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except Exception:
                    pass
            raise ValueError(f"LLM did not return valid JSON. Response was: {response_text}. Error: {str(e)}")

import re  # added missing import for regular expressions in regex cleanups

def group_transactions(client: LLMClient, transactions: List[HTTPTransaction]) -> List[Dict[str, Any]]:
    """Group sequence of HTTP requests into logical transactions using Ollama."""
    request_summaries = []
    for tx in transactions:
        req = tx.request
        body_summary = ""
        if req.body:
            body_summary = req.body[:200] + "..." if len(req.body) > 200 else req.body
            
        request_summaries.append({
            "id": tx.id,
            "method": req.method,
            "url": req.url,
            "path": req.path,
            "body_snippet": body_summary
        })

    prompt = f"""
    You are an expert performance engineer and test automation expert.
    Analyze the following chronological sequence of HTTP requests captured from a user session and group them into logical "transactions" (user actions) suitable for a JMeter script.
    
    A transaction represents a single business action like:
    - "01_Homepage" (loading main page and its initial assets/API config)
    - "02_Login" (sending credentials and getting session token)
    - "03_Search_Product" (API search queries)
    - "04_Add_To_Cart"
    - "05_Checkout"
    
    Assign each request ID to exactly one transaction. Every request must be categorized.
    Provide the output in STRICT JSON format with the schema:
    {{
      "transactions": [
        {{
          "name": "Transaction_Name",
          "request_ids": [1, 2, 3]
        }}
      ]
    }}
    
    Requests to group:
    {json.dumps(request_summaries, indent=2)}
    
    JSON Response:
    """
    
    try:
        res = client.generate_json(prompt)
        return res.get("transactions", [])
    except Exception as e:
        # Fallback grouping (sequential, 1 transaction per request or similar simple grouping)
        print(f"Error grouping transactions with LLM: {e}. Falling back to default groupings.")
        # Group by host/path prefix
        fallback_groups = []
        for tx in transactions:
            fallback_groups.append({
                "name": f"TX_{tx.id}_{tx.request.path.replace('/', '_')[:30]}",
                "request_ids": [tx.id]
            })
        return fallback_groups

def verify_correlations(client: LLMClient, candidates: List[CorrelationCandidate], transactions: List[HTTPTransaction]) -> List[Dict[str, Any]]:
    """Use Ollama to filter correlation candidates and select meaningful dynamic variables."""
    if not candidates:
        return []
        
    candidate_list = []
    for idx, c in enumerate(candidates):
        candidate_list.append({
            "candidate_id": idx,
            "value_preview": c.value[:50] + "..." if len(c.value) > 50 else c.value,
            "source_id": c.source_request_id,
            "source_selector": c.source_selector,
            "target_id": c.target_request_id,
            "target_location": c.target_location,
            "target_key": c.target_key,
            "suggested_var_name": c.suggested_var_name
        })

    prompt = f"""
    You are an expert performance engineer. You need to review candidates for correlation in a JMeter test script.
    Correlation is replacing hardcoded dynamic values (tokens, session IDs, authorization keys, or unique databases IDs) returned from a prior response and sent in a subsequent request.
    
    Review the following candidates and determine:
    1. Is the value actually a dynamic session token, ID, or authorization header? Or is it static/constants/junk that should NOT be correlated (like static version numbers, default flags, constant query configs)?
    2. Suggest a clean, descriptive camelCase variable name (e.g. `csrfToken`, `userId`, `sessionToken`) instead of raw/ugly parameter hints.
    
    Output a list of verified correlations in STRICT JSON format using this schema:
    {{
      "verified_correlations": [
        {{
          "candidate_id": 0,
          "should_correlate": true,
          "final_var_name": "cleanVariableName"
        }}
      ]
    }}
    
    Candidates to review:
    {json.dumps(candidate_list, indent=2)}
    
    JSON Response:
    """
    
    try:
        res = client.generate_json(prompt)
        verified_items = res.get("verified_correlations", [])
        
        # Build map for quick lookup
        verified_map = {item["candidate_id"]: item for item in verified_items}
        
        filtered_correlations = []
        for idx, c in enumerate(candidates):
            v_info = verified_map.get(idx)
            if v_info and v_info.get("should_correlate", False):
                c_dict = c.model_dump()
                c_dict["suggested_var_name"] = v_info.get("final_var_name", c.suggested_var_name)
                filtered_correlations.append(c_dict)
                
        return filtered_correlations
    except Exception as e:
        print(f"Error verifying correlations with LLM: {e}. Keeping all scanner-detected candidates.")
        return [c.model_dump() for c in candidates]

def identify_parameters(client: LLMClient, transactions: List[HTTPTransaction]) -> List[Dict[str, Any]]:
    """Scan request bodies and query parameters to find inputs to parameterize (e.g. usernames, passwords, search strings)."""
    request_payloads = []
    for tx in transactions:
        req = tx.request
        if req.body or req.query_params:
            request_payloads.append({
                "id": tx.id,
                "url": req.url,
                "query_params": req.query_params,
                "body": req.body[:500] if req.body else None
            })
            
    if not request_payloads:
        return []
        
    prompt = f"""
    You are an expert performance engineer writing JMeter load tests.
    Identify values in the following HTTP request payloads (query parameters or request body keys) that represent test user inputs which should be parameterized (e.g. credentials, search inputs, form submissions) so they can be driven by a CSV Data Set Config.
    Do NOT parameterize static session IDs, application configurations, system flags, content-types, or numbers like offsets.
    
    Provide the output in STRICT JSON format:
    {{
      "parameters": [
        {{
          "request_id": 3,
          "location": "body",  // 'body' or 'query'
          "key": "username",   // parameter key/name in payload
          "value": "john.doe", // original hardcoded value to replace
          "var_name": "username" // proposed JMX variable name (e.g., username)
        }}
      ]
    }}
    
    Requests to analyze:
    {json.dumps(request_payloads, indent=2)}
    
    JSON Response:
    """
    
    try:
        res = client.generate_json(prompt)
        return res.get("parameters", [])
    except Exception as e:
        print(f"Error identifying parameters with LLM: {e}.")
        return []
