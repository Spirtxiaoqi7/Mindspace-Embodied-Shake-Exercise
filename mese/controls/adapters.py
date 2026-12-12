"""One observation, one action. Predictions are scored, never used as measurements."""

from .fields import fields, integer, label, number, vector

CHANNELS = ("hand", "body", "lift")
INTENTS = {
    "open": [0.0] * 6,
    "close": [1.0] * 6,
    "pinch": [0.68, 0.94, 0.8, 0.06, 0.06, 0.06],
    "point": [0.65, 0.88, 0.02, 0.9, 0.9, 0.9],
}


def direct(action, joints):
    fields(action, optional=CHANNELS)
    if not action:
        raise ValueError("需要至少一个控制目标")
    commands = {}
    if "hand" in action:
        commands["hand"] = vector(action["hand"], 6)
    if "body" in action:
        body = fields(action["body"], optional=joints)
        if not body:
            raise ValueError("全身控制至少指定一个关节")
        commands["body"] = {
            k: number(v, joints[k]["min"], joints[k]["max"]) for k, v in body.items()
        }
    if "lift" in action:
        commands["lift"] = number(action["lift"])
    return commands


def vla(payload, joints):
    fields(payload, ["action"])
    return direct(payload["action"], joints), {}


def wam(payload, joints):
    fields(payload, ["action", "prediction"])
    pred = fields(payload["prediction"], ["heightMm", "afterMs"])
    prediction = {
        "heightMm": number(pred["heightMm"], -2000, 2000),
        "afterMs": integer(pred["afterMs"], 5, 5000),
    }
    return direct(payload["action"], joints), {"prediction": prediction}


def llm(payload, joints):
    fields(payload, ["intent"], ["strength"])
    intent = label(payload["intent"])
    if intent == "home":
        fields(payload, ["intent"])
        return {"body": {k: j["home"] for k, j in joints.items()}}, {"intent": intent}
    if intent not in INTENTS:
        raise ValueError("未知意图，可选 " + ", ".join((*INTENTS, "home")))
    if intent == "open" and "strength" in payload:
        raise ValueError("open 无需指定强度")
    scale = number(payload.get("strength", 1.0))
    return {"hand": [v * scale for v in INTENTS[intent]]}, {"intent": intent}


def agent(payload, joints):
    fields(payload, ["task"], ["action", "output"])
    meta = {"task": label(payload["task"], 160)}
    if "output" in payload:
        value = fields(payload["output"], ["transport", "device", "event"])
        if value["transport"] not in ("wifi", "infrared"):
            raise ValueError("输出事件仅支持 wifi、infrared")
        # A software outbox, deliberately independent of device drivers.
        meta["output"] = {k: label(v, 64) for k, v in value.items()}
    if "action" not in payload and "output" not in meta:
        raise ValueError("Agent 需要动作或输出事件")
    return direct(payload["action"], joints) if "action" in payload else {}, meta


ADAPTERS = {"vla": vla, "wam": wam, "llm": llm, "agent": agent}
EXAMPLES = {
    "vla": {
        "action": {"hand": [0.7, 0.93, 0.9, 0.3, 0.2, 0.1], "body": {"right_elbow_joint": -0.5}}
    },
    "wam": {
        "action": {"hand": [1.0] * 6, "lift": 0.67},
        "prediction": {"heightMm": 39, "afterMs": 900},
    },
    "llm": {"intent": "point", "strength": 0.9},
    "agent": {
        "task": "测试外设事件与右臂目标",
        "action": {"body": {"right_elbow_joint": -0.7}},
        "output": {"transport": "infrared", "device": "lab.light", "event": "on"},
    },
}
