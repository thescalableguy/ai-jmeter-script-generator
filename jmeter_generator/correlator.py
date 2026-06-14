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
        # We only care about meaningful values—skip empty strings, short values, and booleans.
        val_str = str(data).strip()
        if val_str and len(val_str) > 4 and val_str.lower() not in ('true', 'false', 'null'):
            results.append((path, val_str))
    return results

def extract_response_sources(tx: HTTPTransaction) -> List[Dict[str, str]]:
    """Extract potential correlation source values from response headers and body."""
    sources = []
    resp = tx.response
    
    # Look for security tokens and session IDs in headers.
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
            # Pull the actual value from the Set-Cookie definition.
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
        
        # Redirect paths can also leak the session ID.
        if 'jsessionid' in h.value.lower() and h_name != 'set-cookie':
            match = re.search(r'jsessionid=([^;\s\"\'&>]+)', h.value, re.IGNORECASE)
            if match:
                jsid = match.group(1)
                if len(jsid) > 4:
                    sources.append({
                        "value": jsid,
                        "location": "header",
                        "selector": f"regex:(?i){h.name}:\\s*.*?;jsessionid=([^;\\s\"'>]+)",
                        "type": "regex",
                        "key_hint": "jsessionid"
                    })

    # Now inspect the response payload.
    if resp.body:
        # J2EE servers love rewriting URLs with session IDs. Let's find those in the markup.
        jsessionid_pattern = r';jsessionid=([A-Za-z0-9\-_\.]+)'
        jsids = re.findall(jsessionid_pattern, resp.body, re.IGNORECASE)
        for jsid in set(jsids):
            if len(jsid) > 4:
                sources.append({
                    "value": jsid,
                    "location": "body",
                    "selector": "regex:;jsessionid=([^\"\\'>\\s;?&#]+)",
                    "type": "regex",
                    "key_hint": "jsessionid"
                })

        # Parse structured JSON to find leaf values.
        try:
            json_data = json.loads(resp.body)
            leaves = walk_json(json_data)
            for path, val in leaves:
                # Grab the last field name to suggest a human-readable variable name.
                key_hint = path.split('.')[-1].split('[')[-1].replace(']', '').replace("'", "").replace('"', '')
                sources.append({
                    "value": val,
                    "location": "body",
                    "selector": path,
                    "type": "json",
                    "key_hint": key_hint
                })
        except json.JSONDecodeError:
            # Fall back to regex scanning for UUIDs/tokens in raw text or HTML.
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
    
    # Keeps track of response values mapped to where they were born (tx ID, URL, location).
    response_vault: Dict[str, List[Dict[str, Any]]] = {}
    
    for idx, tx in enumerate(transactions):
        # Check if the request consumes any values we collected from previous responses.
        req = tx.request
        
        # Handle cases where the HAR missed response bodies but the session ID suddenly appears.
        jsid_val = None
        jsessionid_match = re.search(r'jsessionid=([A-Za-z0-9\-_\.]+)', req.path, re.IGNORECASE)
        if jsessionid_match:
            jsid_val = jsessionid_match.group(1)
        else:
            # Fall back to URL query parameters
            for param in req.query_params:
                if param.get("name", "").lower() == "jsessionid":
                    jsid_val = param.get("value", "")
                    break
                    
        if jsid_val and jsid_val not in response_vault:
            # Trace it back to the landing page which kicked off the session.
            first_tx_id = transactions[0].id if transactions else 1
            first_tx_url = transactions[0].request.url if transactions else req.url
            response_vault[jsid_val] = [{
                "tx_id": first_tx_id,
                "url": first_tx_url,
                "location": "body",
                "selector": "regex:;jsessionid=([^\"\\'>\\s;?&#]+)",
                "type": "regex",
                "key_hint": "jsessionid"
            }]
            
        # Match tokens sent in custom request headers.
        for h in req.headers:
            # Skip Cookie headers—JMeter's Cookie Manager takes care of these natively.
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
                        
        # Check URL query strings for matching values.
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
                    
        # Check semicolon path parameters or dynamic segments.
        for val, sources in response_vault.items():
            if val in req.path:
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
                        target_location="path",
                        target_key="path",
                        suggested_var_name=src["key_hint"]
                    ))
                    
        # Check if request payloads contain correlated values.
        if req.body:
            is_json = False
            try:
                # Walk JSON bodies to find where our tokens are submitted.
                req_json = json.loads(req.body)
                is_json = True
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
                
            # Text-based search for non-JSON payloads.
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
                            
        # Save values from the response so later requests can bind to them.
        sources = extract_response_sources(tx)
        for src in sources:
            val = src["value"]
            if val not in response_vault:
                response_vault[val] = []
            
            # One extraction rule per transaction is enough.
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
