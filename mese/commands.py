"""Workbench commands. Every state change runs on the authoritative clock lock."""

from .controls.fields import flag, identifier
from .controls.router import Conflict
from .glove import Glove
from .hand.physics import bench_world


def command(rt, data):
    op = identifier(data.get("op"))
    glove, router = rt.glove, rt.router
    reset_ops = ("mode", "curve", "swap", "defaults", "item", "reset", "stopDemo")
    if op == "hardware" and not isinstance(data.get("data"), dict):
        raise ValueError("硬件参数格式错误")
    if rt.recorder and (
        op in reset_ops
        or (op == "hardware" and (data["data"].get("op") in ("profile", "calibrate") or rt.limit))
    ):
        raise Conflict("此操作会重设场景或标定，请先结束采集")
    if rt.limit and op in ("dial", "override", "settings"):
        raise Conflict("整轮采集期间保持手套输入和采样设置不变")
    if rt.hardware.collecting and (
        op in reset_ops
        or op in ("override", "settings", "dial", "pause", "step", "body", "home", "fixture")
        or (op == "hardware" and data["data"].get("op") not in ("calibrate", "testPose"))
    ):
        raise Conflict("请先完成或取消本轮标定")
    note = ""
    if op == "pause":
        rt.paused = flag(data["value"])
    elif op == "step":
        if not rt.paused:
            raise Conflict("请先暂停再单步")
        rt.step()
    elif op == "reset":
        rt.reset()
    elif op == "item":
        item = identifier(data.get("item", rt.world.item))
        condition = identifier(data.get("condition", rt.world.condition))
        rt.world = bench_world(item, condition)
        rt.reset()
    elif op == "mode":
        glove.mode(data["mode"], data.get("port", 9))
        if glove.sim.mode != "manual":
            if rt.interactive:
                glove.settings({"loop": False})
            rt.reset()
        else:
            router.release(rt.seq, ["hand", "lift"])
            rt.paused = False
    elif op == "stopDemo":
        rt.end_demo()
    elif op == "dial":
        glove.manual(data)
        router.release(rt.seq, ["hand", "lift"])
        rt.paused = False
    elif op == "settings":
        glove.settings(data)
    elif op == "override":
        glove.override(data["port"], data.get("value"))
        router.release(rt.seq, ["hand"])
        rt.paused = False
    elif op == "curve":
        glove.curve(data)
        rt.reset()
    elif op == "swap":
        glove.swap(data["a"], data["b"])
        rt.reset()
    elif op == "defaults":
        rt.glove = Glove()
        if rt.interactive:
            rt.glove.mode("manual")
            rt.glove.settings({"loop": False})
        rt.reset()
    elif op == "body":
        rt.body.apply(data["joints"])
        router.release(rt.seq, ["body"])
        rt.paused = False
    elif op == "home":
        rt.body.reset()
        rt.epoch += 1
        router.cancel_predictions(rt.seq)
        router.release(rt.seq, ["body"])
        rt.paused = False
    elif op == "fixture":
        prior = rt.frame["body"]["fixture"]
        rt.body.fixture(flag(data["enabled"]), data["x"], data["y"], data["height"])
        if any(data[k] != prior[k] for k in ("enabled", "x", "y", "height")):
            rt.epoch += 1
            router.cancel_predictions(rt.seq)
        rt.paused = False
    elif op == "hardware":
        note = rt.hardware.command(data["data"])
        if rt.hardware.collecting and glove.sim.mode != "manual":
            rt.end_demo()
        rt.follow_if_requested()
    elif op == "sensor":
        rt.sensors.configure(data["kind"], data["enabled"])
    elif op == "release":
        router.release(rt.seq)
        note = "已归还手部控制，全身保留最后的关节目标"
    elif op == "record":
        if data.get("mode") == "stop":
            if not rt.recorder:
                raise Conflict("没有正在采集的实验")
            rt.recorder.finish()
            return {"note": "正在完成写入", "id": rt.recorder.id}
        if data.get("mode") not in ("start", "cycle"):
            raise ValueError("未知采集方式")
        run = rt.record(data["task"], data["mode"] == "cycle")
        rt.revision += 1
        return {"note": "开始采集", "id": run}
    else:
        raise ValueError("没有这项操作")
    if op in ("body", "home", "dial", "settings", "override", "fixture", "sensor", "mode", "pause"):
        router.event("operator", rt.seq, command=data)
    if op in ("home", "fixture"):
        rt.step()
    if op in reset_ops or op in ("settings", "override"):
        rt.revision += 1
    return {"note": note}
