from pathlib import Path
import json
import time
from model_scheduler import ModelScheduler  # 导入模型调度器
class ContextManager:
    def __init__(self, model, WORKDIR=None, THRESHOLD=50000, keep_recent=3):
        self.WORKDIR = WORKDIR or Path.cwd()
        self.THRESHOLD = THRESHOLD
        self.TRANSCRIPT_DIR = self.WORKDIR / ".transcripts"
        self.KEEP_RECENT = keep_recent
        self.MODEL = ModelScheduler(name="上下文管理器").set_strategy(model)


    def estimate_tokens(self, messages: list) -> int:
        """Rough token count: ~4 chars per token."""
        return len(str(messages)) // 4


    # -- Layer 1: micro_compact - replace old tool results with placeholders --
    def micro_compact(self, messages: list) -> list:
        # Collect (msg_index, part_index, tool_result_dict) for all tool_result entries
        tool_results = []
        for msg_idx, msg in enumerate(messages):
            if msg["role"] == "user" and isinstance(msg.get("content"), list):
                for part_idx, part in enumerate(msg["content"]):
                    if isinstance(part, dict) and part.get("type") == "tool_result":
                        tool_results.append((msg_idx, part_idx, part))
        if len(tool_results) <= self.KEEP_RECENT:
            return messages
        # Find tool_name for each result by matching tool_use_id in prior assistant messages
        tool_name_map = {}
        for msg in messages:
            if msg["role"] == "assistant":
                content = msg.get("content", [])
                if isinstance(content, list):
                    for block in content:
                        if hasattr(block, "type") and block.type == "tool_use":
                            tool_name_map[block.id] = block.name
        # Clear old results (keep last KEEP_RECENT)
        to_clear = tool_results[:-self.KEEP_RECENT]
        for _, _, result in to_clear:
            if isinstance(result.get("content"), str) and len(result["content"]) > 100:
                tool_id = result.get("tool_use_id", "")
                tool_name = tool_name_map.get(tool_id, "unknown")
                result["content"] = f"[Previous: used {tool_name}]"
        return messages


    # -- Layer 2: auto_compact - save transcript, summarize, replace messages --
    def auto_compact(self, messages: list) -> list:
        # Save full transcript to disk
        self.TRANSCRIPT_DIR.mkdir(exist_ok=True)
        transcript_path = self.TRANSCRIPT_DIR / f"transcript_{int(time.time())}.jsonl"
        with open(transcript_path, "w") as f:
            for msg in messages:
                f.write(json.dumps(msg, default=str) + "\n")
        print(f"[transcript saved: {transcript_path}]")
        # Ask LLM to summarize
        conversation_text = json.dumps(messages, default=str, ensure_ascii=False)[:80000]
        response = self.MODEL.chat(
            system="You are a helpful assistant that summarizes conversations. Extract key info, decisions, and context. Be concise but informative.",
            messages=[{"role": "user", "content":
            "Summarize this conversation for continuity. Include: "
            "1) What was accomplished, 2) Current state, 3) Key decisions made. "
            "Be concise but preserve critical details.\n\n" + conversation_text}],
            max_tokens=2000
        )
        summary = response.content[0].text
        # Replace all messages with compressed summary
        return [
            {"role": "user", "content": f"[Conversation compressed. Transcript: {transcript_path}]\n\n{summary}"},
            {"role": "assistant", "content": "Understood. I have the context from the summary. Continuing."},
        ]