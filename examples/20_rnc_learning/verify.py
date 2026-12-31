# Native closed-loop regression; uses actual graph, not precomputed anti-noise.
import argparse
from pathlib import Path
import json
import math
import sys
import wave
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from example_support import load, dynamic, GraphCompiler, checked, cmake
from orpheus_core.server.observation import observation_targets, workbench_profile


def pcm(path):
    with wave.open(str(path)) as w:
        assert w.getsampwidth() == 2 and w.getnchannels() == 2 and w.getframerate() == 2000
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64).reshape(-1,2)/32768


def rms(a):
    return float(np.sqrt(np.mean(a*a)))


def fir(input_audio, coeffs):
    return np.column_stack([sum(np.convolve(input_audio[:, i], coeffs[o,i], mode="full")[:len(input_audio)]
                           for i in range(2)) for o in range(2)])


def coeffs(env, ident):
    params = next(n["params"] for n in env["graph"]["nodes"] if n["id"]==ident)
    return np.array([float(x) for x in params["coefficients"].split(",")]).reshape(2,2,params["taps"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-built",action="store_true",help="Reuse current-source DLLs from example 20 dual-path run")
    args=parser.parse_args()
    path=ROOT/"examples/20_rnc_learning/project.yaml"
    mapping=yaml.safe_load(path.read_text(encoding="utf-8"))["environment_files"]
    work=ROOT/"build/rnc-learning-verification"; work.mkdir(parents=True,exist_ok=True)
    libraries=ROOT/"build/example-runs/20_rnc_learning-project/libraries"
    if not args.reuse_built:
        cmake(["cmake","--build",ROOT/"build","--target","example_series_runner","rnc_learning_runner"])
    results=[]
    runner=ROOT/"build/tests/example_series_runner.exe"
    probe_keys=["weight_norm","reference_energy","gradient_norm","effective_mu","learning_ticks","updates","limit_hits"]
    for idx,(name,entry) in enumerate(mapping.items()):
        out=work/str(idx);out.mkdir(exist_ok=True)
        project,registry=load(path,out,environment=name)
        if idx==0 and not args.reuse_built:
            plan,pp,libraries=dynamic(project,registry,out)
        else:
            plan=GraphCompiler(registry).compile(project,backend="dynamic")
            pp=out/"plan.json"; pp.write_text(json.dumps(plan.__dict__,ensure_ascii=False,indent=2),encoding="utf-8")
        assert plan.sample_rate==2000 and plan.block_size==1 and plan.schedule["tick"]==1
        env=yaml.safe_load((path.parent/entry).read_text(encoding="utf-8"))
        profile=workbench_profile(plan,observation_targets(plan),env["workbench"],project.interface_bindings)
        assert len(profile["tracks"])>=15
        output=checked([runner,pp,libraries,"1","60000",*[v for key in probe_keys for v in ("anc__weights",key)]],cwd=out).stdout
        values={line.split()[3]:float(line.split()[4]) for line in output.splitlines() if line.startswith("RESULT 60000 anc__weights ")}
        x,d,e,y,v=[pcm(next(out.rglob(n+".wav"))) for n in ("reference","disturbance","residual","speaker","unrelated_noise")]
        assert x.shape==d.shape==e.shape==y.shape==v.shape==(60000,2)
        assert not np.any(y[:2]),"Control must start with zero weights"
        P=coeffs(env,"primary"); S=np.pad(coeffs(env,"secondary"),((0,0),(0,0),(1,0)))
        p_err=float(np.max(np.abs(d-fir(x,P))))
        closure=float(np.max(np.abs(e-d-fir(y,S)-v)))
        assert p_err<8e-5 and closure<1.1e-4, (p_err,closure)
        dry,residual,spk,nonrelated=[rms(a[-10000:]) for a in (d,e,y,v)]
        assert int(values["learning_ticks"])==30000
        if idx==0:
            assert residual < dry*.01 and values["limit_hits"]==0
        elif idx==1:
            assert np.array_equal(e,d) and not np.any(y)
        elif idx==2:
            assert residual>dry*1.5 and values["limit_hits"]>0
        else:
            assert nonrelated>0 and residual>nonrelated*.75 and residual<dry*.85
        row=dict(environment=name,dry_rms=dry,residual_rms=residual,spk_rms=spk,unrelated_rms=nonrelated,
                 per_mic_residual_rms=[rms(e[-10000:,i]) for i in range(2)],
                 attenuation_db=20*math.log10(residual/dry) if residual else None,
                 primary_error_max=p_err,closure_error_max=closure,probes=values)
        results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    hot=work/"hot";hot.mkdir(exist_ok=True)
    project,registry=load(path,hot,environment=next(iter(mapping)))
    plan=GraphCompiler(registry).compile(project,backend="dynamic")
    pp=hot/"plan.json";pp.write_text(json.dumps(plan.__dict__,ensure_ascii=False,indent=2),encoding="utf-8")
    print(checked([ROOT/"build/tests/rnc_learning_runner.exe",pp,libraries],cwd=hot).stdout)
    (work/"result.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
