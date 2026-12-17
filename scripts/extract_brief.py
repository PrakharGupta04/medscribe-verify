import json

transcript_path = r"C:\Users\praba\.gemini\antigravity\brain\2822c996-9e08-4e50-aa31-b07e708ac70e\.system_generated\logs\transcript_full.jsonl"
with open(transcript_path, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if "ROLE" in line and "senior full-stack" in line:
            obj = json.loads(line)
            content = obj.get("content", "")
            with open("scratch/brief_full.txt", "w", encoding="utf-8") as out:
                out.write(content)
            print(f"Full found on line {idx}, length {len(content)}")
            break
