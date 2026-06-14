from typing import TypedDict, List, Dict, Any, Optional
from langgraph.graph import StateGraph, END
from .har_parser import parse_recording_file
from .correlator import scan_for_correlations
from .agents import LLMClient, group_transactions, verify_correlations, identify_parameters
from .jmx_builder import build_jmx_xml

class WorkflowState(TypedDict):
    file_path: str
    ollama_model: str
    ollama_url: str
    transactions: List[Any]
    grouped_transactions: List[Dict[str, Any]]
    correlations: List[Dict[str, Any]]
    parameters: List[Dict[str, Any]]
    jmx_content: str
    output_jmx_path: str
    logs: List[str]
    progress_percent: int
    current_step: str

def parse_node(state: WorkflowState) -> Dict[str, Any]:
    """Node 1: Parse and normalize HAR / Charles recordings."""
    log_msgs = list(state.get("logs", []))
    log_msgs.append(f"Starting HAR parsing on: {state['file_path']}")
    
    try:
        transactions = parse_recording_file(state["file_path"])
        msg = f"HAR parsed successfully. Extracted {len(transactions)} API/Page requests (excluding static assets)."
        log_msgs.append(msg)
        return {
            "transactions": transactions,
            "logs": log_msgs,
            "progress_percent": 20,
            "current_step": "Parsing Completed"
        }
    except Exception as e:
        log_msgs.append(f"Error parsing HAR file: {str(e)}")
        raise e

def group_node(state: WorkflowState) -> Dict[str, Any]:
    """Node 2: Group requests into logical user transactions."""
    log_msgs = list(state.get("logs", []))
    log_msgs.append("Grouping HTTP requests into logical user transactions using Ollama...")
    
    client = LLMClient(model_name=state["ollama_model"], base_url=state["ollama_url"])
    try:
        groups = group_transactions(client, state["transactions"])
        msg = f"Transaction classification complete. Grouped requests into {len(groups)} transactions."
        log_msgs.append(msg)
        for g in groups:
            log_msgs.append(f" - Transaction '{g['name']}': {len(g['request_ids'])} requests")
        return {
            "grouped_transactions": groups,
            "logs": log_msgs,
            "progress_percent": 45,
            "current_step": "Grouping Completed"
        }
    except Exception as e:
        log_msgs.append(f"Error grouping transactions: {str(e)}")
        raise e

def correlate_node(state: WorkflowState) -> Dict[str, Any]:
    """Node 3: Identify dynamic variable correlations."""
    log_msgs = list(state.get("logs", []))
    log_msgs.append("Scanning requests and responses for correlation candidates...")
    
    # Run programmatic exact-match/regex scanner
    candidates = scan_for_correlations(state["transactions"])
    log_msgs.append(f"Found {len(candidates)} raw value matches between response bodies and subsequent requests.")
    
    # Filter candidates via Ollama LLM
    client = LLMClient(model_name=state["ollama_model"], base_url=state["ollama_url"])
    try:
        verified = verify_correlations(client, candidates, state["transactions"])
        msg = f"Auto-correlation analysis complete. Established {len(verified)} verified correlation rules."
        log_msgs.append(msg)
        for rule in verified:
            log_msgs.append(f" - Correlated '{rule['suggested_var_name']}' from Tx {rule['source_request_id']} -> Tx {rule['target_request_id']} ({rule['target_key']})")
        return {
            "correlations": verified,
            "logs": log_msgs,
            "progress_percent": 70,
            "current_step": "Correlations Completed"
        }
    except Exception as e:
        log_msgs.append(f"Error correlating parameters: {str(e)}")
        raise e

def parameterize_node(state: WorkflowState) -> Dict[str, Any]:
    """Node 4: Identify values to parameterize using CSV."""
    log_msgs = list(state.get("logs", []))
    log_msgs.append("Scanning request bodies and query parameters for parameterization opportunities...")
    
    client = LLMClient(model_name=state["ollama_model"], base_url=state["ollama_url"])
    try:
        parameters = identify_parameters(client, state["transactions"])
        msg = f"Parameterization analysis complete. Identified {len(parameters)} fields to parameterize."
        log_msgs.append(msg)
        for p in parameters:
            log_msgs.append(f" - Parameterized key '{p['key']}' in Request {p['request_id']} as '${{{p['var_name']}}}'")
        return {
            "parameters": parameters,
            "logs": log_msgs,
            "progress_percent": 85,
            "current_step": "Parameterization Completed"
        }
    except Exception as e:
        log_msgs.append(f"Error parameterizing inputs: {str(e)}")
        raise e

def generate_jmx_node(state: WorkflowState) -> Dict[str, Any]:
    """Node 5: Generate JMeter XML script (.jmx)."""
    log_msgs = list(state.get("logs", []))
    log_msgs.append("Generating final JMX XML structure...")
    
    try:
        jmx_xml = build_jmx_xml(
            transactions=state["transactions"],
            grouped_tx=state["grouped_transactions"],
            correlations=state["correlations"],
            parameters=state["parameters"]
        )
        
        # Write to path
        jmx_path = state["output_jmx_path"]
        with open(jmx_path, 'w', encoding='utf-8') as f:
            f.write(jmx_xml)
            
        log_msgs.append(f"JMeter script built and saved successfully to: {jmx_path}")
        return {
            "jmx_content": jmx_xml,
            "logs": log_msgs,
            "progress_percent": 100,
            "current_step": "Generation Completed"
        }
    except Exception as e:
        log_msgs.append(f"Error generating JMX file: {str(e)}")
        raise e

def build_workflow_graph() -> StateGraph:
    """Build and compile the LangGraph state machine."""
    workflow = StateGraph(WorkflowState)
    
    # Add nodes
    workflow.add_node("parse_har", parse_node)
    workflow.add_node("group_transactions", group_node)
    workflow.add_node("detect_correlations", correlate_node)
    workflow.add_node("parameterize_inputs", parameterize_node)
    workflow.add_node("generate_jmx", generate_jmx_node)
    
    # Set entry point
    workflow.set_entry_point("parse_har")
    
    # Link nodes sequentially
    workflow.add_edge("parse_har", "group_transactions")
    workflow.add_edge("group_transactions", "detect_correlations")
    workflow.add_edge("detect_correlations", "parameterize_inputs")
    workflow.add_edge("parameterize_inputs", "generate_jmx")
    workflow.add_edge("generate_jmx", END)
    
    return workflow.compile()
