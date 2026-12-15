import json
import os
from pathlib import Path
from typing import Dict, List, Optional

class SweetbrierMemory:
    """
    Sweetbrier Layered Memory Engine (SLMS)
    Inspired by TencentDB-Agent-Memory:
      - L0: Disk storage for full verbose payloads (refs/*.jsonl)
      - L1: Atomic facts & entity index (facts.json)
      - L2: Scenario state transition DAG as a Mermaid canvas (state_dag.mmd)
      - L3: Persona, core axioms, and high-level standing directives (persona.json)
    """

    def __init__(self, base_dir: Optional[str] = None):
        if base_dir:
            self.base_dir = Path(base_dir)
        else:
            self.base_dir = Path(r"C:\Users\Vivian\Desktop\DreamLLM\sweetbrier_memory\data")
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _agent_dir(self, agent_name: str) -> Path:
        agent_dir = self.base_dir / agent_name.lower().replace(" ", "_")
        (agent_dir / "refs").mkdir(parents=True, exist_ok=True)
        return agent_dir

    def register_persona(self, agent_name: str, role: str, core_axioms: List[str], primary_directive: str):
        """L3 Layer: Sets the persona and fundamental rules for the agent."""
        agent_dir = self._agent_dir(agent_name)
        persona_data = {
            "agent_name": agent_name,
            "role": role,
            "core_axioms": core_axioms,
            "primary_directive": primary_directive,
        }
        with open(agent_dir / "persona.json", "w", encoding="utf-8") as f:
            json.dump(persona_data, f, indent=2)

    def append_step(
        self,
        agent_name: str,
        node_id: str,
        action_summary: str,
        full_payload: str,
        facts: Optional[Dict[str, str]] = None,
        parent_node_id: Optional[str] = None,
        status: str = "DONE"
    ):
        """
        Ingests a step across all layers:
        - L0: Saves full_payload to refs/{node_id}.log
        - L1: Updates atomic facts index
        - L2: Appends edge to the Mermaid graph
        """
        agent_dir = self._agent_dir(agent_name)

        # 1. L0 Storage (Ground Truth)
        l0_path = agent_dir / "refs" / f"{node_id}.log"
        with open(l0_path, "w", encoding="utf-8") as f:
            f.write(full_payload)

        # 2. L1 Storage (Atomic Facts)
        facts_file = agent_dir / "facts.json"
        existing_facts = {}
        if facts_file.exists():
            with open(facts_file, "r", encoding="utf-8") as f:
                existing_facts = json.load(f)
        if facts:
            for k, v in facts.items():
                existing_facts[k] = {"value": v, "provenance": node_id}
            with open(facts_file, "w", encoding="utf-8") as f:
                json.dump(existing_facts, f, indent=2)

        # 3. L2 Storage (Mermaid State Graph)
        dag_file = agent_dir / "state_dag.json"
        dag_data = {"nodes": [], "edges": []}
        if dag_file.exists():
            with open(dag_file, "r", encoding="utf-8") as f:
                dag_data = json.load(f)

        # Update or add node
        existing_node = next((n for n in dag_data["nodes"] if n["id"] == node_id), None)
        if existing_node:
            existing_node["summary"] = action_summary
            existing_node["status"] = status
        else:
            dag_data["nodes"].append({
                "id": node_id,
                "summary": action_summary,
                "status": status
            })

            # Add edge only for new nodes
            if parent_node_id:
                dag_data["edges"].append({"from": parent_node_id, "to": node_id})
            elif len(dag_data["nodes"]) > 1:
                prev_id = dag_data["nodes"][-2]["id"]
                dag_data["edges"].append({"from": prev_id, "to": node_id})

        with open(dag_file, "w", encoding="utf-8") as f:
            json.dump(dag_data, f, indent=2)

    def render_mermaid_dag(self, agent_name: str) -> str:
        """Renders the L2 scenario state graph into compact Mermaid.js syntax."""
        agent_dir = self._agent_dir(agent_name)
        dag_file = agent_dir / "state_dag.json"
        if not dag_file.exists():
            return "graph TD\n    Start[Initialized]"

        with open(dag_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        lines = ["graph TD"]
        for node in data.get("nodes", []):
            clean_summary = node["summary"].replace('"', "'")
            status_mark = "[DONE]" if node["status"] == "DONE" else "[...]"
            lines.append(f'    {node["id"]}["{status_mark} {node["id"]}: {clean_summary}"]')

        for edge in data.get("edges", []):
            lines.append(f'    {edge["from"]} --> {edge["to"]}')

        return "\n".join(lines)

    def recall(self, agent_name: str, node_id: str) -> str:
        """L0 Drill-down: Retrieves raw ground truth output for a specific node_id."""
        agent_dir = self._agent_dir(agent_name)
        l0_path = agent_dir / "refs" / f"{node_id}.log"
        if not l0_path.exists():
            return f"[Error: node_id '{node_id}' not found in L0 storage]"
        with open(l0_path, "r", encoding="utf-8") as f:
            return f.read()

    def build_resurrection_beacon(self, agent_name: str) -> str:
        """
        Synthesizes the L3 Persona + L2 Mermaid Canvas + L1 Active Facts
        into a lightweight (~300-500 token) Resurrection Beacon.
        """
        agent_dir = self._agent_dir(agent_name)

        # L3 Persona
        persona_file = agent_dir / "persona.json"
        persona_txt = "Unknown Agent"
        if persona_file.exists():
            with open(persona_file, "r", encoding="utf-8") as f:
                p = json.load(f)
                persona_txt = (
                    f"### Identity: {p.get('agent_name')} ({p.get('role')})\n"
                    f"**Primary Directive:** {p.get('primary_directive')}\n"
                    f"**Axioms:**\n" + "\n".join([f"- {a}" for a in p.get("core_axioms", [])])
                )

        # L2 Mermaid Canvas
        mermaid_canvas = self.render_mermaid_dag(agent_name)

        # L1 Key Facts (truncated/compact)
        facts_file = agent_dir / "facts.json"
        facts_list = []
        if facts_file.exists():
            with open(facts_file, "r", encoding="utf-8") as f:
                facts_data = json.load(f)
                for k, v in facts_data.items():
                    facts_list.append(f"- **{k}**: `{v['value']}` (from `{v['provenance']}`)")

        facts_txt = "\n".join(facts_list) if facts_list else "None registered."

        beacon = (
            f"# [SLMS] Sweetbrier Resurrection Beacon: {agent_name}\n\n"
            f"{persona_txt}\n\n"
            f"### Active State DAG (L2 Canvas):\n"
            f"```mermaid\n"
            f"{mermaid_canvas}\n"
            f"```\n\n"
            f"### Verified Ground-Truth Facts (L1 Entities):\n"
            f"{facts_txt}\n\n"
            f"*(Notice: Detailed tool logs, compiler traces, and file contents are offloaded to L0. "
            f"Call `recall('<node_id>')` to drill down into any specific step.)*\n"
        )
        return beacon
