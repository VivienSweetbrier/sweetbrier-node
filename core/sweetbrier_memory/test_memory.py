import os
from engine import SweetbrierMemory

def run_test():
    print("=== Testing Sweetbrier Layered Memory System ===")
    mem = SweetbrierMemory()

    agent = "Jamie"

    # L3: Persona
    mem.register_persona(
        agent_name=agent,
        role="Reverse Engineering & Low-Level ASM Specialist",
        core_axioms=[
            "Strict cycle-accurate SNES 65c816 hardware fidelity",
            "Preserve registers with PHA/PHX/PHY before JSLs",
            "Offload verbose compiler logs to maintain high reasoning bandwidth"
        ],
        primary_directive="Deconstruct SNES HDMA tables and build the Rainbow.gif copperlist compiler"
    )

    # Step 1: Ingest gen_hdma.py (Simulate 5KB tool output)
    sample_raw_log_1 = "Lines 1-120: open('StevesParty.asm').readlines()...\n" + ("DEBUG_DUMP_HEX_0x2132 " * 200)
    mem.append_step(
        agent_name=agent,
        node_id="step_001",
        action_summary="Parsed gen_hdma.py for $2132 register color math",
        full_payload=sample_raw_log_1,
        facts={"gen_hdma_path": r"C:\Users\Vivian\Desktop\Mario\EssentialBaserom2\UberASMTool\level\gen_hdma.py"}
    )

    # Step 2: Unroll color channels
    mem.append_step(
        agent_name=agent,
        node_id="step_002",
        action_summary="Isolated TableRG and TableB split write patterns",
        full_payload="TableRG: db $01, $val1, $val2\nTableB: db $01, $val3\nTarget register: $2132",
        facts={"target_register": "$2132", "channels": "RG on $4332, B on $4342"}
    )

    # Step 3: Compile test gradient
    mem.append_step(
        agent_name=agent,
        node_id="step_003",
        action_summary="Compiled 224-line 15-bit SNES RGB test gradient",
        full_payload="db $01, $2F, $4A ... (224 lines of Asar assembly)",
        facts={"scanline_count": "224", "color_depth": "15-bit RGB"}
    )

    # Step 4: Scaffold Rainbow UI
    mem.append_step(
        agent_name=agent,
        node_id="step_004",
        action_summary="Scaffolded Next.js page at /rainbow with visual preview",
        full_payload="export default function RainbowGif() { ... }",
        facts={"route": "http://localhost:3000/rainbow"}
    )

    print("\n--- SIMULATING SERVER CRASH & REBOOT ---")
    beacon = mem.build_resurrection_beacon(agent)
    print("\n[Generated Resurrection Beacon]:\n")
    print(beacon)

    # Verification metrics
    char_count = len(beacon)
    est_tokens = char_count // 4
    print(f"Beacon Size: {char_count} chars (~{est_tokens} tokens)")
    assert est_tokens < 600, f"Beacon too large! {est_tokens} tokens"

    # Test L0 Drill-down
    print("\n--- TESTING L0 RECALL (Drill-down into step_001) ---")
    recalled = mem.recall(agent, "step_001")
    print(f"Recalled {len(recalled)} bytes from step_001.")
    assert "DEBUG_DUMP_HEX_0x2132" in recalled
    print("SUCCESS: Full ground-truth payload safely retrieved without bloating the beacon!")

if __name__ == "__main__":
    run_test()
