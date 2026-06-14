import json
import re
from typing import List, Dict, Any, Tuple, Optional
from pydantic import BaseModel
from .har_parser import HTTPTransaction, HTTPRequest, HTTPResponse

class CorrelationCandidate(BaseModel):
    value: str
    source_request_id: int
    source_request_url: str
    source_location: str  # 'body' or 'header'
    source_selector: str  # JSONPath (e.g., '$.token') or Header name
    source_type: str      # 'json' or 'regex' or 'header'
    target_request_id: int
    target_request_url: str
    target_location: str  # 'query', 'body', or 'header'
    target_key: str       # Parameter name or header name
    suggested_var_name: str

def walk_json(data: Any, path: str = "$") -> List[Tuple[str, str]]:
    """Walk a JSON object and return a list of (jsonpath, value) tuples for all leaf nodes."""
    results = []
    if isinstance(data, dict):
        for k, v in data.items():
            # Handle special characters in key names for JSONPath
            safe_key = f"['{k}']" if '-' in k or '.' in k or ' ' in k else f".{k}"
            new_path = f"{path}{safe_key}"
            results.extend(walk_json(v, new_path))
    elif isinstance(data, list):
        for idx, item in enumerate(data):
            new_path = f"{path}[{idx}]"
            results.extend(walk_json(item, new_path))
    else:
        # Convert leaves to string and filter out trivial values (empty, very short, or simple booleans/numbers like 0, 1)
        val_str = str(data).strip()
        if val_str and len(val_str) > 4 and val_str.lower() not in ('true', 'false', 'null'):
            results.append((path, val_str))
    return results

def extract_response_sources(tx: HTTPTransaction) -> List[Dict[str, str]]:
    """Extract potential correlation source values from response headers and body."""
    sources = []
    resp = tx.response
    
    # 1. Check response headers (e.g. Set-Cookie, Authorization, custom tokens)
    for h in resp.headers:
        h_name = h.name.lower()
        if h_name in ('authorization', 'x-auth-token', 'token', 'jwt'):
            sources.append({
                "value": h.value,
                "location": "header",
                "selector": h.name,
                "type": "header",
                "key_hint": h_name
            })
        elif h_name == 'set-cookie':
            # Extract cookie value
            match = re.match(r'^([^=]+)=([^;]+)', h.value)
            if match:
                cookie_name, cookie_val = match.groups()
                if len(cookie_val) > 4:
                    sources.append({
                        "value": cookie_val,
                        "location": "header",
                        "selector": f"Set-Cookie:{cookie_name}",
                        "type": "header",
                        "key_hint": cookie_name
                    })

    # 2. Check response body
    if resp.body:
        # Check if it is JSON
        try:
            json_data = json.loads(resp.body)
            leaves = walk_json(json_data)
            for path, val in leaves:
                # Key hint is the last part of JSONPath
                key_hint = path.split('.')[-1].split('[')[-1].replace(']', '').replace("'", "").replace('"', '')
                sources.append({
                    "value": val,
                    "location": "body",
                    "selector": path,
                    "type": "json",
                    "key_hint": key_hint
                })
        except json.JSONDecodeError:
            # For non-JSON, we could search for interesting values like tokens/UUIDs using regex
            # e.g., finding UUIDs or oauth tokens
            uuid_pattern = r'[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}'
            uuids = re.findall(uuid_pattern, resp.body)
            for uuid in set(uuids):
                sources.append({
                    "value": uuid,
                    "location": "body",
                    "selector": f"regex:({uuid})",
                    "type": "regex",
                    "key_hint": "id"
                })
                
    return sources

def scan_for_correlations(transactions: List[HTTPTransaction]) -> List[CorrelationCandidate]:
    """Scan transactions to find candidate values that are sent in subsequent requests."""
    candidates = []
    
    # Map to store all values we have seen in prior responses
    # Key: value string, Value: list of source definitions
    response_vault: Dict[str, List[Dict[str, Any]]] = {}
    
    for idx, tx in enumerate(transactions):
        # 1. First, check if the current request is consuming any values we saw in prior responses
        req = tx.request
        
        # Check headers
        for h in req.headers:
            # Skip checking Cookie headers since CookieManager will handle them automatically
            if h.name.lower() == 'cookie':
                continue
            for val, sources in response_vault.items():
                if val in h.value:
                    for src in sources:
                        candidates.append(CorrelationCandidate(
                            value=val,
                            source_request_id=src["tx_id"],
                            source_request_url=src["url"],
                            source_location=src["location"],
                            source_selector=src["selector"],
                            source_type=src["type"],
                            target_request_id=tx.id,
                            target_request_url=req.url,
                            target_location="header",
                            target_key=h.name,
                            suggested_var_name=src["key_hint"]
                        ))
                        
        # Check query parameters
        for param in req.query_params:
            param_val = param.get("value", "")
            if param_val in response_vault:
                for src in response_vault[param_val]:
                    candidates.append(CorrelationCandidate(
                        value=param_val,
                        source_request_id=src["tx_id"],
                        source_request_url=src["url"],
                        source_location=src["location"],
                        source_selector=src["selector"],
                        source_type=src["type"],
                        target_request_id=tx.id,
                        target_request_url=req.url,
                        target_location="query",
                        target_key=param.get("name", ""),
                        suggested_var_name=src["key_hint"]
                    ))
                    
        # Check request body
        if req.body:
            # Check if request body is JSON
            is_json = False
            try:
                req_json = json.loads(req.body)
                is_json = True
                # Scan JSON values
                json_leaves = walk_json(req_json)
                for path, leaf_val in json_leaves:
                    if leaf_val in response_vault:
                        for src in response_vault[leaf_val]:
                            key_name = path.split('.')[-1].split('[')[-1].replace(']', '').replace("'", "").replace('"', '')
                            candidates.append(CorrelationCandidate(
                                value=leaf_val,
                                source_request_id=src["tx_id"],
                                source_request_url=src["url"],
                                source_location=src["location"],
                                source_selector=src["selector"],
                                source_type=src["type"],
                                target_request_id=tx.id,
                                target_request_url=req.url,
                                target_location="body",
                                target_key=key_name,
                                suggested_var_name=src["key_hint"]
                            ))
            except json.JSONDecodeError:
                pass
                
            # If not JSON, do a substring scan of raw body
            if not is_json:
                for val, sources in response_vault.items():
                    if val in req.body:
                        for src in sources:
                            candidates.append(CorrelationCandidate(
                                value=val,
                                source_request_id=src["tx_id"],
                                source_request_url=src["url"],
                                source_location=src["location"],
                                source_selector=src["selector"],
                                source_type=src["type"],
                                target_request_id=tx.id,
                                target_request_url=req.url,
                                target_location="body",
                                target_key="raw_body",
                                suggested_var_name=src["key_hint"]
                            ))
                            
        # 2. Record the current response values to the vault for future requests
        sources = extract_response_sources(tx)
        for src in sources:
            val = src["value"]
            if val not in response_vault:
                response_vault[val] = []
            
            # Avoid adding duplicate sources from same transaction
            if not any(x["tx_id"] == tx.id for x in response_vault[val]):
                response_vault[val].append({
                    "tx_id": tx.id,
                    "url": tx.request.url,
                    "location": src["location"],
                    "selector": src["selector"],
                    "type": src["type"],
                    "key_hint": src["key_hint"]
                })
                
    return candidates
