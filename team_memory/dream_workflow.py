"""Host for the pinned Anthropic Cookbook Lead script. Team extensions live outside the script."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import subprocess
import time
from tempfile import TemporaryDirectory

from team_memory import memory_dream
from team_memory import dream_directory
from team_memory.dream_history import inspect_answer

BRIDGE = Path(__file__).resolve().parents[1] / "dream_runtime" / "bridge.cjs"


def _write(target, value):
    tmp=target.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False),encoding="utf-8")
    # 短时扫盘占用不改变文件内容，仍按原子替换交给接收方。
    for attempt in range(6):
        try:
            tmp.replace(target)
            return
        except PermissionError:
            if os.name!="nt" or attempt==5:
                raise
            time.sleep(.025*(attempt+1))


def _read(target):
    return json.loads(target.read_text(encoding="utf-8-sig"))


def _dispatch(task_path, memory, source, digest, model, wrapper):
    slot = task_path.name.split(".")[0]
    try:
        job=_read(task_path)
        if slot=="organizer":
            if job["agent"]!="memory-organizer":
                raise ValueError()
            result=dream_directory.organize(memory)
        else:
            name=f"inputs/{slot}.txt"
            if job["agent"]!="transcript-analyzer" or name+" " not in job["brief"]:
                raise ValueError()
            raw=source.read_bytes()
            if sha256(raw).digest()!=digest:
                raise ValueError()
            transcript=json.loads(raw)
            def analyze(model=None):
                if transcript.get("dream_input",{}).get("kind")=="answer":
                    return inspect_answer(transcript,model=model)
                return memory_dream.analyze_transcript(transcript, model=model)
            report=(wrapper(analyze,model) if wrapper and transcript.get("dream_input",{}).get("kind")!="answer"
                    else analyze(model=model))
            if source.read_bytes()!=raw:
                raise ValueError()
            result=dream_directory.add_analysis(memory,slot,report)
    except Exception as exc:
        # Never shuttle transcript text, traceback or model replies through Lead.
        result={"error":"Task failed: "+type(exc).__name__}
    _write(task_path.with_name(slot+".result.json"),result)


def execute(transcripts, *, model=None, wrapper=None, group_size=3, directory=None):
    """One bounded invocation. Non-secret fixture runs may request a fresh retained directory."""
    if not transcripts or not 1<=len(transcripts)<=20 or not 1<=group_size<=20:
        raise ValueError("请提供 1 至 20 份已授权的会话。")
    if directory is None:
        with TemporaryDirectory(prefix="dream-") as tmp:
            return execute(transcripts,model=model,wrapper=wrapper,group_size=group_size,
                           directory=Path(tmp)/"run")
    runtime=shutil.which("node")
    if not runtime:
        raise ValueError("梦境未运行。本机缺少 Node.js，已有知识仍可查阅。")
    run=Path(directory).resolve()
    run.mkdir(parents=True,exist_ok=False)
    inputs,threads,memory=run/'inputs',run/'threads',run/'memory'
    for folder in [inputs,threads,memory]:
        folder.mkdir()
    assigned={}
    for i,transcript in enumerate(transcripts):
        code=f"{i:02d}"
        item=inputs/(code+".txt")
        _write(item,transcript)
        assigned[code]=(item,sha256(item.read_bytes()).digest())
    _write(run/'manifest.json',dict(files=[f"inputs/{k}.txt" for k in assigned],
                                     memDir='memory',groupSize=group_size))
    env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","SYSTEMDRIVE","WINDIR","TEMP","TMP"}}
    env["DREAM_BRIDGE_TIMEOUT_MS"]="160000"
    deadline=time.monotonic()+360
    proc=subprocess.Popen([runtime,str(BRIDGE)],cwd=run,stdin=subprocess.DEVNULL,env=env,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    tasks={}
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            while proc.poll() is None:
                for code in [*assigned,"organizer"]:
                    task=threads/(code+".task.json")
                    if code in tasks or not task.is_file():
                        continue
                    path,checksum=assigned.get(code,(None,None))
                    tasks[code]=pool.submit(_dispatch,task,memory,path,checksum,
                                            model if path else None,wrapper if path else None)
                for job in list(tasks.values()):
                    if job.done():
                        job.result()
                if time.monotonic()>deadline:
                    raise ValueError("梦境执行超过本轮时间限制，已停止。")
                time.sleep(.015)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    if proc.returncode or not (run/"workflow-result.json").exists():
        raise ValueError("Lead 脚本未正常完成，请检查运行环境和校验记录。")
    summary=_read(run/'workflow-result.json')
    if not summary["organized"]:
        raise ValueError("整理员未成功完成，本次不更新可查阅目录。")
    report=dream_directory.read_report(memory)
    index=(memory/'_index.md').read_text(encoding='utf-8-sig') if (memory/'_index.md').exists() else ""
    pages={p.stem:p.read_text(encoding='utf-8-sig') for p in memory.glob('*.md')
           if p.stem!='_index' and not p.is_symlink()}
    report.update(workflow=summary,index=index,pages=pages,changed=False)
    return report


def batches(rows, *, sources=None):
    """同一份已授权会话下的主判断共用一个分析任务。没有原会话的材料显式标为重建。"""
    groups={}
    for row in rows:
        origin=(sources or {}).get(row['id'])
        key=(("session",origin["session"]["id"]) if origin else
             ("material",row["refs"][0]["材料编号"],str(row["refs"][0]["版本"])))
        groups.setdefault(key,([],origin))[0].append(row)
    return [memory_dream.record_transcript(records,original=origin) for records,origin in groups.values()]
