"""库外原件。仅登记指定样例，按次检查权限与摘要。新增材料保存在独立项目目录。"""
from pathlib import Path, PureWindowsPath
from hashlib import sha256
from decimal import Decimal, InvalidOperation
from threading import Lock
import base64, binascii, json, ntpath, os, re

from team_memory.library import BASE, Missing

PROJECT = Path(os.environ.get('TEAM_MEMORY_PROJECT') or BASE / 'examples').resolve()
MANIFEST = BASE / 'source_manifest.json'
ROLES = {'visitor': '访客', 'newcomer': '新成员', 'member': '完整成员'}
GRANTS = {'visitor': {'visitor'}, 'newcomer': {'newcomer', 'visitor'}, 'member': set(ROLES)}
NO_ACCESS = '未找到可访问的原件，请核对编号或授权范围。'
MAX_BYTES = 256 * 1024
SAVE_LOCK = Lock()


def checked_path(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path != root / relative:
        raise ValueError('原件位置不在获准目录内。')
    return path


def decode_text(content):
    if not 1 <= len(content) <= MAX_BYTES:
        raise ValueError('请使用 256 KB 以内的非空文本文件。')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('原件需要采用 UTF-8 编码。') from None
    if not text.strip() or re.search(r'[\x00-\x08\x0b-\x0c\x0e-\x1f]', text):
        raise ValueError('请使用可阅读的文本文件。')
    return text.splitlines()


def filename_ok(name):
    # Project archives must remain readable after moving from Linux to Windows.
    return (isinstance(name, str) and len(name) <= 78 and
            re.fullmatch(r'[\w（）、() -][\w（）、() .-]*\.(?:txt|md|csv)', name, re.I)
            and not name.startswith((' ', '-'))
            and not (ntpath.isreserved(name) if hasattr(ntpath, 'isreserved')
                     else PureWindowsPath(name).is_reserved()))


class Originals:
    def __init__(self, project=PROJECT, role='member', manifest=MANIFEST):
        self.root = Path(project).resolve()
        self.role = role
        self.grants = GRANTS[role]
        self.registered = json.loads(Path(manifest).read_text('utf-8-sig'))
        self.correction_ledger = None

    def records(self):
        for code, record in self.registered.items():
            if record['permission'] in self.grants:
                yield dict(record, code=code, path='首轮样例/' + record['path'])
        if self.role != 'member':
            return
        folder = checked_path(self.root, '项目原件')
        if not folder.is_dir():
            return
        for item in sorted(folder.iterdir()):
            if not re.fullmatch('[0-9a-f]{64}', item.name) or not item.is_dir():
                continue
            item = checked_path(folder, item.name)
            files = list(item.iterdir())
            if len(files) == 1 and filename_ok(files[0].name):
                yield dict(code='X' + item.name[:12], path=files[0].relative_to(self.root).as_posix(),
                           permission='member', version=1, sha256=item.name)

    def record(self, code):
        matches = [v for v in self.records() if v['code'] == code]
        if len(matches) != 1:
            raise Missing(NO_ACCESS)
        return matches[0]

    def batch_keys(self):
        return [key for key in self.registered if re.fullmatch('[A-Z][A-Z0-9]{0,8}',key) and key+'-CL' in self.registered]

    def catalog(self, q=''):
        if not isinstance(q, str) or len(q) > 120:
            raise ValueError('请输入文件名或编号。')
        records = list(self.records())
        allowed = {r['code'] for r in records}
        hits = [r for r in records if q.strip().casefold() in (r['code']+' '+Path(r['path']).name).casefold()]
        return dict(role=self.role, label=ROLES[self.role], hits=hits,
                    batches=[s for s in self.batch_keys() if {s, s+'-CL', 'P1'} <= allowed])

    def read(self, code, version=1):
        rec = self.record(code)
        if type(version) is not int or version != rec['version']:
            raise Missing(NO_ACCESS)
        try:
            with checked_path(self.root, rec['path']).open('rb') as f:
                content = f.read(MAX_BYTES + 1)
        except OSError:
            raise ValueError(f'{code} 原件缺失或不可读，请检查项目目录。') from None
        if sha256(content).hexdigest() != rec['sha256']:
            raise ValueError(f'{code} 原件与登记版本不一致，请核对原文件。已暂停引用和复算。')
        return dict(source=rec, lines=decode_text(content))

    def current(self,code):
        return self.read(code,self.record(code)['version'])

    def check_pointers(self, source):
        if not isinstance(source, str) or len(source)>300:
            raise ValueError('请核对出处文字，最长 300 字。')
        for code, version, first, last in re.findall(r'【([A-Za-z0-9-]+) v([0-9]+)(?: 第([0-9]+)(?:-([0-9]+))?行)?】', source):
            doc = self.read(code, int(version))
            if first and not 1 <= int(first) <= int(last or first) <= len(doc['lines']):
                raise ValueError('引用行号超出原件范围，请检查起止行。')

    def store(self, name, payload):
        if self.role != 'member':
            raise Missing(NO_ACCESS)
        if not filename_ok(name) or not isinstance(payload, str):
            raise ValueError('文件名请使用中英文、数字、下划线或常用括号，格式为 TXT、MD 或 CSV。')
        try:
            content = base64.b64decode(payload, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError('请重新选择原件。') from None
        decode_text(content)
        digest = sha256(content).hexdigest()
        with SAVE_LOCK:
            for rec in self.records():
                if rec['sha256'] == digest:
                    self.read(rec['code'], rec['version'])
                    return dict(source=rec, duplicate=True)
                if rec['code'] == 'X' + digest[:12]:
                    raise ValueError('原件编号冲突，未保存。')
            folder = checked_path(self.root, '项目原件/' + digest)
            try:
                folder.mkdir(parents=True, exist_ok=False)
                target = checked_path(folder, name)
                with target.open('xb') as f:
                    f.write(content)
            except OSError:
                raise ValueError('未能完整保存，请检查项目原件目录与剩余空间。') from None
            rec = self.read('X' + digest[:12])['source']
            return dict(source=rec, duplicate=False)

    def paused_fields(self, batch):
        """The server binds this check to the current project's correction ledger."""
        return self.correction_ledger.paused_fields(batch) if self.correction_ledger else set()

    def calculate(self, batch):
        result = self._compute(batch)
        if self.paused_fields(batch):
            raise ValueError('本批有暂停使用的计算项。请在复算与纠错中核对可用结果。')
        return result

    def metric(self, batch, key):
        result = self._compute(batch)
        paused = self.paused_fields(batch)
        if key in paused:
            raise ValueError('该计算项已暂停，请先复核相关依据。')
        span = [] if 'window' in paused else [result['start'], result['end']]
        return result[key], span, result['sources']

    def _compute(self, batch):
        if batch == 'P1':
            self.read('P1')
            raise ValueError('文献只给出定义和基准范围。还缺本批工况、带时间单位的升力序列和统计窗口，无法给出本批结果。')
        if batch not in self.catalog()['batches']:
            raise Missing(NO_ACCESS)
        docs = [self.current(key) for key in ('P1', batch, batch+'-CL')]
        data = compute(batch, *(doc['lines'] for doc in docs))
        data['sources'] = [doc['source'] for doc in docs]
        return data


def reference_speed(batch,reference,card):
    if len(reference)<10 or 'U平均＝2 Umax / 3' not in reference[8]:
        raise ValueError('缺少参考速度定义。')
    if len(card)<7 or not card[0].startswith('教学算例 '+batch+'　') or '按 P1 速度定义' not in card[6]:
        raise ValueError('工况编号或参考速度未核对。')
    matches=re.findall(r'P1 的二维抛物线形式，峰值 ([0-9]+\.?[0-9]*) m/s，',card[3])
    if len(matches)!=1 or '均匀入口' in card[3] or Decimal(matches[0])<=0:
        raise ValueError('入口剖面、峰值或单位不明确。')
    return 2*Decimal(matches[0])/3


def compute(batch, reference, card, series):
    """适用范围限定为第一阶段的二维教学模板。任何依据不完整时整组复算停止。"""
    if (len(reference) < 10 or 'U平均＝2 Umax / 3' not in reference[8]
            or 'Re＝U平均 D / ν。St＝f D / U平均' not in reference[9]):
        raise ValueError('缺少可核对的参考速度或公式定义。')
    if (len(card) < 7 or not card[0].startswith('教学算例 '+batch+'　')
            or '按 P1 速度定义' not in card[6] or '约定该段为稳定周期窗口' not in card[5]):
        raise ValueError('工况编号、参考定义或稳定窗口约定不完整。')

    def number(line, pattern):
        found = re.findall(pattern, line)
        if len(found) != 1:
            raise ValueError('工况参数或单位不完整，无法复算。')
        value = Decimal(found[0])
        if value <= 0:
            raise ValueError('工况参数应大于零。')
        return value

    u = reference_speed(batch,reference,card)
    d = number(card[2], r'圆柱 D＝([0-9]+\.?[0-9]*) m，')
    nu = number(card[2], r'ν＝([0-9]+\.?[0-9]*) m²/s。')
    umax = number(card[3], r'P1 的二维抛物线形式，峰值 ([0-9]+\.?[0-9]*) m/s，')
    integration = number(card[4], r'时间积分步长 ([0-9]+\.?[0-9]*) s。')
    step = number(card[4], r'升力系数每 ([0-9]+\.?[0-9]*) s 导出一次')
    windows = re.findall(r'([A-Z][A-Z0-9]*)升力时序\.csv 的 (\d+\.\d+) 至 (\d+\.\d+) s（含首尾）', '\n'.join(card))
    if len(windows)>1:raise ValueError('统计窗口不唯一，请明确只采用本批的一个窗口。')
    win = windows[0] if windows and windows[0][0]==batch else None
    if not win or not series or series[0] != '算例,时间_s,升力系数_CL_合成':
        raise ValueError('缺少本批窗口、时间单位或对应的升力列。')
    lo, hi = map(Decimal, win[1:])
    if hi<=lo:raise ValueError('窗口起止时刻不合法。')
    points = []
    for line in series[1:]:
        cells = line.split(',')
        if len(cells) != 3 or cells[0] != batch:
            raise ValueError('时序与工况不匹配或记录不完整。')
        try:
            t, y = map(Decimal, cells[1:])
        except InvalidOperation:
            raise ValueError('时间或升力列有无效值。') from None
        if any(not value.is_finite() or abs(value.adjusted())>300 for value in (t,y)):
            raise ValueError('时间或升力列有无效值。')
        if points and t - points[-1][0] != step:
            raise ValueError('采样时间不连续或不符合工况卡的导出间隔。')
        points.append((t, y))
    peaks = [(i+2, t) for i,(t,y) in enumerate(points)
             if 0 < i < len(points)-1 and lo <= t <= hi and points[i-1][1] < y > points[i+1][1]]
    if len(peaks) < 3 or peaks[0][1] != lo or peaks[-1][1] != hi:
        raise ValueError('窗口首尾没有可核对的同相峰，或不足两个完整周期。')
    gaps = [b[1]-a[1] for a,b in zip(peaks,peaks[1:])]
    if max(gaps)-min(gaps) > step:
        raise ValueError('峰间隔波动超过一个采样间隔，请先检查周期性。')
    # Local guard for the synthetic stationary, single-frequency exercise only.
    # Compare peak-to-trough ranges per complete period, independent of a constant offset.
    ranges=[]
    for (first,_),(last,_) in zip(peaks,peaks[1:]):
        samples=[y for t,y in points[first-2:last-1]]
        ranges.append(max(samples)-min(samples))
    if max(ranges)-min(ranges)>max(ranges)*Decimal('0.10'):
        raise ValueError('周期内峰谷幅度变化超过教学样例的 10% 提醒线，请复查稳定窗口。')
    freq = (len(peaks)-1)/(hi-lo)
    return dict(batch=batch, diameter=float(d), nu=float(nu), umax=float(umax),
                step=float(step), integration=float(integration), speed=float(u),
                re=float(u*d/nu), frequency=float(freq), st=float(freq*d/u),
                start=str(lo), end=str(hi), periods=len(peaks)-1, duration=str(hi-lo),
                peaks=[dict(line=n, time=str(t)) for n,t in peaks])
