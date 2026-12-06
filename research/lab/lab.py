"""Headless match harness for Automathon 1.0.0 research (binary protocol).

View units: world units, seconds. All in floats.
  self / enemy: dict(x, y, vx, vy, ax, ay, rot, hp, maxhp, cd_mg, cd_ms, cd_sh, cd_da) or None
  bullets: (n,5) [x,y,vx,vy,r]; bullet_owner: (n,) 0=self team 1=enemy team (fixed in view_from_raw)
  missiles: (n,6) [x,y,vx,vy,rot,r]; missile_owner (n,), missile_armed (n,)
  shields: (n,6) [x,y,half_len,half_thick,rot,hp]; shield_owner (n,)
  walls: (n,5) [x,y,half_len,half_thick,rot]
  zone (zx,zy), t (s), dealt, taken (last step), outcome, done
Action: np.array(8) [movx,movy,aimx,aimy, mg,missile,shield,dash] (buttons >0 = pressed).
"""
import os
import subprocess
import sys
import time
import json
import socket
import numpy as np
import zmq

KIT = "/workspace/kit/Automathon_1.0.0_Linux-x86-64"
HEADLESS_DIR = os.path.join(KIT, "Headless")
PYTHONAI = "/workspace/automathon/PythonAI"
sys.path.insert(0, PYTHONAI)

from bridge.binary import (BinaryGym, RawState, SHIP_EXISTS, SHIP_X, SHIP_Y, SHIP_VX, SHIP_VY, SHIP_AIM_X, SHIP_AIM_Y, SHIP_ROT, SHIP_HP, SHIP_MAX_HP, SHIP_CD_MG, SHIP_CD_MISSILE, SHIP_CD_SHIELD, SHIP_CD_DASH,
                           SHIP_EXISTS, B_X, B_Y, B_VX, B_VY, B_RADIUS, B_OWNER,
                           M_X, M_Y, M_VX, M_VY, M_ROT, M_RADIUS, M_OWNER, M_ARMED,
                           S_X, S_Y, S_ROT, S_SIZE_X, S_SIZE_Y, S_HP, S_OWNER,
                           W_X, W_Y, W_SIZE_X, W_SIZE_Y, W_ROT)

ARENA_X, ARENA_Y = 13.70, 7.70
DECISION_INTERVAL = 4
F = 1.0 / 65536.0


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


class Client:
    def __init__(self):
        env = dict(os.environ, DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1")
        for attempt in range(4):
            self.port = free_port()
            proc = subprocess.Popen([os.path.join(HEADLESS_DIR, "Headless"), f"tcp://127.0.0.1:{self.port}"],
                                    cwd=HEADLESS_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.2)
            if proc.poll() is None and _port_open(self.port):
                self.proc = proc
                break
            try:
                proc.kill()
            except Exception:
                pass
            time.sleep(0.2 + attempt)
        else:
            raise RuntimeError("Headless did not open port")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("Headless died at startup")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Headless did not open port")
        time.sleep(0.2)
        self.gym = BinaryGym(tcp_port=str(self.port))

    def close(self):
        try:
            self.gym.close()
        except Exception:
            pass
        if self.proc.poll() is None:
            self.proc.kill()
        try:
            self.proc.wait()  # reap: avoid zombie storms on restart loops
        except Exception:
            pass

    def drain(self):
        """Discard any stale queued replies on the REQ socket.

        A lazy-pirate reconnect (timeout -> __connect__) leaves the server's
        reply to a dead request in flight; on the next connection the reply
        can be delivered FIRST, so every later recv returns the previous
        request's state.  That is the stream-desync that produced phantom
        round-robin rows (bit-identical results for different seeds).
        Draining before every reset makes a poisoned socket self-heal.
        """
        try:
            n = 0
            while self.gym.poller.poll(0):
                self.gym.socket.recv(zmq.NOBLOCK)
                n += 1
                if n > 64:
                    break
            return n
        except Exception:
            return -1

    def reset(self, seed=None, self_on_right=False, density=None):
        opts = {}
        if seed is not None:
            opts["Seed"] = seed
        if density is not None:
            opts["MapDensity"] = density
        if self_on_right:
            opts["SelfOnRight"] = True
        msg = {"Reset": True, "DoneWithTraining": False, "BinaryState": True,
               "ResetOptions": opts if opts else None}
        self.gym.socket.send_string(json.dumps(msg))
        return self._recv()

    def step(self, a_self, a_enemy, frames=DECISION_INTERVAL):
        return self.gym.step(a_self, a_enemy, frames)

    def _recv(self, timeout=1500):
        if self.gym.poller.poll(timeout):
            return RawState(self.gym.socket.recv())
        self.gym.__connect__()
        raise TimeoutError("headless state timeout")


def view_from_raw(raw: RawState, my_team: int):
    """my_team: 0 Green (left) or 1 Red. Owners remapped: 0 = self team."""
    view = {}

    def ship(b):
        if b[SHIP_EXISTS] == 0:
            return None
        s = dict(x=b[SHIP_X] * F, y=b[SHIP_Y] * F, vx=b[SHIP_VX] * F, vy=b[SHIP_VY] * F,
                 ax=b[SHIP_AIM_X] * F, ay=b[SHIP_AIM_Y] * F, rot=b[SHIP_ROT] * F,
                 hp=b[SHIP_HP] * F, maxhp=b[SHIP_MAX_HP] * F,
                 cd_mg=b[SHIP_CD_MG] / 60.0, cd_ms=b[SHIP_CD_MISSILE] / 60.0,
                 cd_sh=b[SHIP_CD_SHIELD] / 60.0, cd_da=b[SHIP_CD_DASH] / 60.0)
        return s

    ss, es = raw.self_ship, raw.enemy_ship
    view["self"] = ship(ss)
    view["enemy"] = ship(es)
    remap = lambda code: code if code == -1 else (0 if code == my_team else 1)

    b = raw.bullets
    n = b.shape[0]
    view["bullets"] = b[:, [B_X, B_Y, B_VX, B_VY, B_RADIUS]].astype(np.float64) * F if n else np.zeros((0, 5))
    view["bullet_owner"] = np.array([remap(o) for o in b[:, B_OWNER]], dtype=np.int8) if n else np.zeros(0, np.int8)

    m = raw.missiles
    n = m.shape[0]
    view["missiles"] = m[:, [M_X, M_Y, M_VX, M_VY, M_ROT, M_RADIUS]].astype(np.float64) * F if n else np.zeros((0, 6))
    view["missile_owner"] = np.array([remap(o) for o in m[:, M_OWNER]], dtype=np.int8) if n else np.zeros(0, np.int8)
    view["missile_armed"] = m[:, M_ARMED].astype(np.int8) if n else np.zeros(0, np.int8)

    sh = raw.shields
    n = sh.shape[0]
    view["shields"] = sh[:, [S_X, S_Y, S_SIZE_X, S_SIZE_Y, S_ROT, S_HP]].astype(np.float64) * F if n else np.zeros((0, 6))
    if n:
        view["shields"][:, 2] *= 0.5  # SIZE cols are full lengths (BoxCollider uses Width/2)
        view["shields"][:, 3] *= 0.5
    view["shield_owner"] = np.array([remap(o) for o in sh[:, S_OWNER]], dtype=np.int8) if n else np.zeros(0, np.int8)
    # shields rows -> [x, y, half_len, half_thick, rot, hp] — same OBB convention as walls
    # (true half-extents: LENGTH=1.5 -> 0.75, HEIGHT=0.2 -> 0.1)

    w = raw.walls
    n = w.shape[0]
    view["walls"] = w[:, [W_X, W_Y, W_SIZE_X, W_SIZE_Y, W_ROT]].astype(np.float64) * F if n else np.zeros((0, 5))
    if n:
        view["walls"][:, 2] *= 0.5
        view["walls"][:, 3] *= 0.5
    # walls rows -> [x, y, half_len, half_thick, rot]

    view["zone"] = (raw.zone_x * F, raw.zone_y * F)
    view["frame"] = int(raw.header[3])
    view["t"] = int(raw.header[3]) / 60.0
    view["dealt"] = int(raw.header[4]) * F
    view["taken"] = int(raw.header[5]) * F
    view["outcome"] = raw.outcome
    view["done"] = raw.done
    return view


# ---------------- geometry ----------------

def ray_hits_obb(px, py, dx, dy, L, wx, wy, hx, hy, wr):
    c, s = np.cos(-wr), np.sin(-wr)
    rx = c * dx - s * dy
    ry = s * dx + c * dy
    ox = c * (px - wx) - s * (py - wy)
    oy = s * (px - wx) + c * (py - wy)
    t0, t1 = 0.0, L
    ok = True
    for o, d, h in ((ox, rx, hx), (oy, ry, hy)):
        if abs(d) < 1e-12:
            if abs(o) > h:
                ok = False
                break
            continue
        ta = (-h - o) / d
        tb = (h - o) / d
        if ta > tb:
            ta, tb = tb, ta
        t0 = max(t0, ta)
        t1 = min(t1, tb)
        if t0 > t1:
            ok = False
            break
    return ok and t1 >= 0


def segment_blocked(px, py, qx, qy, walls, shields, inflate=0.0):
    """Clear path from p to q (no wall/shield crossing)? inflate: grow half-extents."""
    dx, dy = qx - px, qy - py
    L = (dx * dx + dy * dy) ** 0.5
    if L < 1e-9:
        return False
    dx /= L
    dy /= L
    for r in walls:
        if ray_hits_obb(px, py, dx, dy, L, r[0], r[1], r[2] + inflate, r[3] + inflate, r[4]):
            return True
    for r in shields:
        if ray_hits_obb(px, py, dx, dy, L, r[0], r[1], r[2] + inflate, r[3] + inflate, r[4]):
            return True
    return False


def dist_to_obbs(px, py, obbs, vx=0.0, vy=0.0, horizon=0.0):
    """Rough distance from point (moving at v for horizon) to each obb surface (approx, axis-aligned bound)."""
    xi, yi = px + vx * horizon, py + vy * horizon
    out = []
    for r in obbs:
        c, s = np.cos(-r[4]), np.sin(-r[4])
        dxr, dyr = xi - r[0], yi - r[1]
        lx = c * dxr - s * dyr
        ly = s * dxr + c * dyr
        qx = max(abs(lx) - r[2], 0.0)
        qy = max(abs(ly) - r[3], 0.0)
        out.append((qx * qx + qy * qy) ** 0.5)
    return out
