"""FunctionGemma's native single-call subset for the mission's L1 read tools."""
from dataclasses import dataclass
import re
from urllib.parse import urlsplit

DEVELOPER = "You are a model that can do function calling with the following functions"
START = "<start_function_call>"
END = "<end_function_call>"
VALUE = r"<escape>([A-Za-z0-9.-]{1,64})<escape>"
CALL = re.compile(r"<start_function_call>call:([a-z_]+)\{([^\n]*)\}<end_function_call>")
ARGUMENT = re.compile(r"([a-z_]+):" + VALUE)
TOOLS = {
    "read_patient": ("patient_id", "Read the current synthetic patient's demographics by ID."),
    "find_observations": ("code", "Find observations for the current synthetic patient by code."),
}


@dataclass(frozen=True)
class Call:
    name: str
    field: str
    value: str


def schema():
    return [
        {"type": "function", "function": {"name": name, "description": description, "parameters": {
            "type": "object", "properties": {field: {"type": "string"}},
            "required": [field], "additionalProperties": False,
        }}}
        for name, (field, description) in TOOLS.items()
    ]


def parse(text):
    """Return one syntactically valid string argument, no-call, or a hard error."""
    output = text.strip().removesuffix("<end_of_turn>").strip()
    if output.endswith(END + "<start_function_response>"):
        output = output.removesuffix("<start_function_response>")
    parsed = CALL.fullmatch(output)
    if parsed:
        name, arguments = parsed.groups()
        arg = ARGUMENT.fullmatch(arguments)
        if arg:
            return Call(name, *arg.groups())
        raise ValueError("Malformed FunctionGemma argument")
    if START in output or END in output or "<escape>" in output or output.startswith("call:"):
        raise ValueError("Malformed FunctionGemma control markers")
    return None


def validate(call, *, patient_id, offered_tools):
    """Validate within an already scoped synthetic environment episode."""
    if call is None:
        return None
    if call.name not in TOOLS or call.field != TOOLS[call.name][0]:
        raise ValueError("Unknown tool or argument")
    if call.name == "read_patient" and call.value == patient_id and "read-chart" in offered_tools:
        return {"tool": "read-chart", "args": {"type": "Patient", "id": patient_id}}
    if (call.name == "find_observations" and re.fullmatch(r"\d{3,5}-\d", call.value)
            and "search-results" in offered_tools):
        return {"tool": "search-results", "args": {"type": "Observation", "params": {"code": call.value}}}
    raise ValueError("Action falls outside the episode allowlist")


def execute_one(client, episode, text, *, scoped_patient):
    """Call only the existing authenticated client for its current episode."""
    if urlsplit(client.base_url).hostname not in {"127.0.0.1", "::1"}:
        raise ValueError("A loopback simulator endpoint is required")
    expected = "Patient/" + scoped_patient
    if episode["observation"]["briefing"]["patient"] != expected:
        raise ValueError("Episode patient does not match the local scope")
    allowed = {tool["name"] for tool in episode["tools"]}
    action = validate(parse(text), patient_id=scoped_patient, offered_tools=allowed)
    if action is None:
        return None
    result = client.step(episode["episodeId"], action)
    if result["info"].get("refused"):
        raise PermissionError("Simulator refused the action")
    evidence = result["observation"]["result"]
    rows = evidence.get("resources", [evidence.get("resource")])
    for row in rows:
        subject = "Patient/" + row["id"] if row["resourceType"] == "Patient" else row["subject"]["reference"]
        if subject != expected:
            raise PermissionError("Simulator returned evidence outside the episode scope")
    return result


def load_checkpoint(snapshot):
    """Load from a user-provided, pinned local snapshot. No Hub lookup or remote code."""
    from pathlib import Path
    import torch
    from transformers import AutoModelForCausalLM, AutoProcessor

    snapshot = Path(snapshot).resolve(strict=True)
    if not snapshot.is_dir() or not (snapshot / "model.safetensors").is_file():
        raise ValueError("Provide the pinned local Safetensors snapshot directory")
    processor = AutoProcessor.from_pretrained(snapshot, local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(
        snapshot, local_files_only=True, trust_remote_code=False, use_safetensors=True, dtype=torch.float32
    ).eval()
    return processor, model


def propose(processor, model, prompt, max_new_tokens=96):
    """Generate no more than one bounded L1 proposal using the native template."""
    import torch

    if not 1 <= max_new_tokens <= 96:
        raise ValueError("Use an output budget from 1 to 96")
    messages = [{"role": "developer", "content": DEVELOPER}, {"role": "user", "content": prompt}]
    inputs = processor.apply_chat_template(messages, tools=schema(), add_generation_prompt=True,
                                           return_dict=True, return_tensors="pt")
    length = inputs["input_ids"].shape[-1]
    if length > 1536:
        raise ValueError("The prompt exceeds the 1536-token input budget")
    with torch.inference_mode():
        generated = model.generate(**inputs, do_sample=False, max_new_tokens=max_new_tokens,
                                   pad_token_id=processor.eos_token_id)
    completion = generated[0][length:]
    text = processor.decode(completion, skip_special_tokens=False)
    eos = getattr(processor, "eos_token", None)
    if eos:
        text = text.removesuffix(eos)
    return text, length, len(completion)
