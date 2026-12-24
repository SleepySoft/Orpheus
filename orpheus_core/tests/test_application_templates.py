"""Compile-target template contracts and real generated Data ID application."""
from pathlib import Path
import subprocess
import sys
import pytest
from orpheus_core.registry import Registry
from orpheus_core.project import ProjectLoader
from orpheus_core.tuning_import import inspect_model
from orpheus_core.tuning_package import TuningPackage, TuningGroup, TuningEntry, encode_json
from orpheus_core.app_templates import export_application, validate_model
from orpheus_core.builder import run_cmake_with_msvc_env

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/17_stereo_clarity_pro/project.yaml"
TEMPLATE = "win.qt.audio_processor"
NATIVE = "win.native.audio_processor"

def load_example():
    registry = Registry([ROOT/"components"]); registry.scan()
    return ProjectLoader(registry, package_root=ROOT/"workspace").load(EXAMPLE), registry

def gain_fixture(tmp_path, mode=2,two=False):
    import yaml
    doc={"version":"0.1.0","metadata":{"name":"Gain template fixture"},"sample_rate":48000,
         "block_size":128,"flow_mode":"task_sequence","target":"win",
         "graph":{"nodes":[
             {"id":"source","component":"orpheus.builtin.device_in","params":{"channels":2,"sample_rate":48000,"source":"loopback"}},
             {"id":"gain","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":mode,**({"gains":"1,1"} if mode==2 else {"smoothing_ms":50})}},
             {"id":"sink","component":"orpheus.builtin.device_out","params":{"channels":2,"sample_rate":48000}}],
             "connections":[{"from":"source:out","to":"gain:in"},{"from":"gain:out","to":"sink:in"}]}}
    if two:
        doc["graph"]["nodes"].insert(2,{"id":"gain2","component":"orpheus.builtin.gain",
                                        "params":{"channels":2,"gain_mode":mode,"smoothing_ms":50}})
        doc["graph"]["connections"][1:] = [{"from":"gain:out","to":"gain2:in"},{"from":"gain2:out","to":"sink:in"}]
    path=tmp_path/"gain.yaml";path.write_text(yaml.safe_dump(doc),encoding="utf-8")
    registry=Registry([ROOT/"components"]);registry.scan()
    return ProjectLoader(registry).load(path), registry

def test_example_export_and_source_unchanged(tmp_path):
    source=EXAMPLE.read_bytes();project,registry=load_example()
    binding=inspect_model(project,registry,target="win",backend="generated")
    assert validate_model(binding)==("source","sink")
    dest=tmp_path/"app"
    manifest=export_application(project,registry,ROOT,dest,TEMPLATE,[EXAMPLE.parent/"application_profiles.json"])
    assert manifest["platform"]=="win" and manifest["io_boundary"]=="model_io"
    assert len(manifest["profiles"])==2 and (dest/"application/profiles.ophtune").read_bytes().startswith(b"ORPHTUNE")
    assert (dest/"application/binding.inc").exists() and EXAMPLE.read_bytes()==source
    assert (dest/"application/orpheus_runtime/tuning_switch.h").read_bytes()==(ROOT/"orpheus_runtime/include/orpheus_runtime/tuning_switch.h").read_bytes()
    with pytest.raises(ValueError,match="new output directory"):
        export_application(project,registry,ROOT,dest,TEMPLATE)

def test_template_rejects_wrong_target_and_missing_sink(tmp_path):
    project,registry=load_example()
    binding=inspect_model(project,registry,target="win",backend="generated")
    binding.plan.target="dsp"
    with pytest.raises(ValueError,match="Windows"):validate_model(binding)
    binding.plan.target="win";binding.plan.node_configs.pop("sink")
    with pytest.raises(ValueError,match="device_out"):validate_model(binding)

def test_bulk_profile_generated_executable(tmp_path):
    if sys.platform!="win32":pytest.skip("Windows template only")
    project,registry=gain_fixture(tmp_path)
    binding=inspect_model(project,registry,target="win",backend="generated")
    groups=tuple(TuningGroup(name,name,{},(TuningEntry(("gain",),"gains","f32",(2,),vals),))
                 for name,vals in [("half",(0.5,0.5)),("double",(2.,2.))])
    package=tmp_path/"profiles.json";package.write_bytes(encode_json(TuningPackage(binding.compatibility,groups)))
    dest=tmp_path/"app";export_application(project,registry,ROOT,dest,TEMPLATE,[package])
    build=dest/"build"
    for args in (["cmake","-S",str(dest),"-B",str(build),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release","-DORPHEUS_BUILD_QT_APP=OFF"],
                 ["cmake","--build",str(build),"--target","orpheus_app_verify","--parallel","4"]):
        result=run_cmake_with_msvc_env(args,cwd=tmp_path,build_dir=ROOT/"build")
        assert result.returncode==0,result.stdout+result.stderr
    result=subprocess.run([str(build/"application/orpheus_app_verify.exe"),str(dest/"application/profiles.ophtune")],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert "verified Data IDs" in result.stdout and "deterministic reset" in result.stdout
    rms=[float(x.split()[1]) for x in result.stdout.splitlines() if x.startswith("RMS")]
    assert len(rms)==2 and rms[1]/rms[0]==pytest.approx(4,rel=1e-5)
    assert "HOT PASS: 1 live Data IDs" in result.stdout,result.stdout
    assert "HOT BULK ROLLBACK PASS" in result.stdout


def test_scalar_profile_hot_generated_executable(tmp_path):
    if sys.platform!="win32":pytest.skip("Windows template only")
    project,registry=gain_fixture(tmp_path,mode=0,two=True)
    binding=inspect_model(project,registry,target="win",backend="generated")
    groups=tuple(TuningGroup(name,name,{},(TuningEntry(("gain",),"gain_db","f32",(),a),
                                           TuningEntry(("gain2",),"gain_db","f32",(),b)))
                 for name,a,b in [("quiet",-6.,0.),("louder",0.,6.)])
    package=tmp_path/"profiles.json";package.write_bytes(encode_json(TuningPackage(binding.compatibility,groups)))
    dest=tmp_path/"app";export_application(project,registry,ROOT,dest,TEMPLATE,[package])
    build=dest/"build"
    for args in (["cmake","-S",str(dest),"-B",str(build),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release","-DORPHEUS_BUILD_QT_APP=OFF"],
                 ["cmake","--build",str(build),"--target","orpheus_app_verify","orpheus_app_audio","--parallel","4"]):
        result=run_cmake_with_msvc_env(args,cwd=tmp_path,build_dir=ROOT/"build")
        assert result.returncode==0,result.stdout+result.stderr
    result=subprocess.run([str(build/"application/orpheus_app_verify.exe"),str(dest/"application/profiles.ophtune")],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert "HOT PASS: 2 live Data IDs" in result.stdout,result.stdout
    rms=[float(x.split()[2]) for x in result.stdout.splitlines() if x.startswith("STEADY RMS")]
    hold=int(next(x for x in result.stdout.splitlines() if x.startswith("HOT HOLD FRAMES")).split()[3])
    assert 12000<=hold<12128 # five declared 50 ms time constants at 48 kHz
    hot=float(next(x for x in result.stdout.splitlines() if x.startswith("HOT RMS")).split()[2])
    assert rms[1]/rms[0]==pytest.approx(10**(12/20),rel=.015)
    assert hot==pytest.approx(rms[1],rel=.015)
    # The user's older file is loaded directly by the built shared C++ shell:
    # changed source fingerprints and two missing old slots must not change
    # the verified DSP output or the matching current target set.
    from orpheus_core.tuning_package import encode_binary
    portable_groups=tuple(TuningGroup(g.id,g.name,g.metadata,g.entries+(
        TuningEntry(("removed_gain",),"gain_db","f32",(),1.0),
    )) for g in groups)
    portable=tmp_path/"old_model.ophtune"
    portable.write_bytes(encode_binary(TuningPackage({"graph_sha256":"f"*64},portable_groups)))
    old_result=subprocess.run([str(build/"application/orpheus_app_verify.exe"),str(portable)],capture_output=True,text=True)
    assert old_result.returncode==0,old_result.stdout+old_result.stderr
    assert old_result.stdout==result.stdout
    rebound=tmp_path/"old_app";manifest=export_application(project,registry,ROOT,rebound,NATIVE,[portable])
    assert all(g["match"]["matched"]==2 and g["match"]["file_only"]==1 and not g["match"]["fingerprint_matches"] for g in manifest["profiles"])



@pytest.mark.parametrize("banks,expected",[("on","single=0 double=2"),("off","single=2 double=0")])
def test_mixed_bulk_scalar_hot_generated_executable(tmp_path,banks,expected):
    if sys.platform!="win32":pytest.skip("Windows template only")
    import yaml
    doc={"version":"0.1.0","metadata":{"name":"Mixed template fixture"},"sample_rate":48000,
         "block_size":128,"flow_mode":"task_sequence","target":"win","double_bank":banks,
         "graph":{"nodes":[
             {"id":"source","component":"orpheus.builtin.device_in","params":{"channels":2,"sample_rate":48000,"source":"loopback"}},
             {"id":"bulk1","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":2,"gains":"1,1"}},
             {"id":"bulk2","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":2,"gains":"1,1"}},
             {"id":"scalar","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":0,"smoothing_ms":50}},
             {"id":"sink","component":"orpheus.builtin.device_out","params":{"channels":2,"sample_rate":48000}}],
             "connections":[{"from":a+":out","to":b+":in"} for a,b in zip(
                 ["source","bulk1","bulk2","scalar"],["bulk1","bulk2","scalar","sink"])]}}
    path=tmp_path/"mixed.yaml";path.write_text(yaml.safe_dump(doc),encoding="utf-8")
    registry=Registry([ROOT/"components"]);registry.scan()
    project=ProjectLoader(registry).load(path)
    binding=inspect_model(project,registry,target="win",backend="generated")
    groups=tuple(TuningGroup(name,name,{},(
        TuningEntry(("bulk1",),"gains","f32",(2,),a),
        TuningEntry(("bulk2",),"gains","f32",(2,),b),
        TuningEntry(("scalar",),"gain_db","f32",(),c)))
        for name,a,b,c in [("quiet",(0.5,0.75),(1.,0.5),-6.),("louder",(1.,0.5),(1.25,2.),6.)])
    package=tmp_path/"profiles.json";package.write_bytes(encode_json(TuningPackage(binding.compatibility,groups)))
    dest=tmp_path/"app";export_application(project,registry,ROOT,dest,TEMPLATE,[package])
    build=dest/"build"
    for args in (["cmake","-S",str(dest),"-B",str(build),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release","-DORPHEUS_BUILD_QT_APP=OFF"],
                 ["cmake","--build",str(build),"--target","orpheus_app_verify","orpheus_app_audio","--parallel","4"]):
        result=run_cmake_with_msvc_env(args,cwd=tmp_path,build_dir=ROOT/"build")
        assert result.returncode==0,result.stdout+result.stderr
    result=subprocess.run([str(build/"application/orpheus_app_verify.exe"),str(dest/"application/profiles.ophtune")],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert "HOT PASS: 3 live Data IDs" in result.stdout,result.stdout
    assert "HOT BANKS "+expected in result.stdout,result.stdout
    assert "HOT BULK ROLLBACK PASS" in result.stdout and "HOT PENDING REJECTION PASS" in result.stdout
    rms=[float(x.split()[2]) for x in result.stdout.splitlines() if x.startswith("STEADY RMS")]
    hot=float(next(x for x in result.stdout.splitlines() if x.startswith("HOT RMS")).split()[2])
    expected_ratio=((1.25**2+1.**2)/(0.5**2+0.375**2))**0.5*10**(12/20)
    assert rms[1]/rms[0]==pytest.approx(expected_ratio,rel=.015)
    assert hot==pytest.approx(rms[1],rel=.015)


def test_rank2_memory_and_nonpersistent_bulk_hot_generated_executable(tmp_path):
    if sys.platform!="win32":pytest.skip("Windows template only")
    import yaml
    # Keep device endpoints stereo, but exercise a real 32x32 contiguous
    # row-major matrix (4096 bytes, well beyond the 128 scalar-setter budget).
    def matrix(rows,cols,diag=(1.,1.)):
        return tuple((diag[i] if i<2 else 1.) if i==j else 0.
                     for i in range(rows) for j in range(cols))
    def matrix_node(name,rows,cols):
        return {"id":name,"component":"orpheus.builtin.matrix_mul",
                "params":{"rows":rows,"cols":cols,"matrix":",".join(map(str,matrix(rows,cols)))}}
    doc={"version":"0.1.0","metadata":{"name":"Rank2/explicit resource template fixture"},"sample_rate":48000,
         "block_size":128,"flow_mode":"task_sequence","target":"win","double_bank":"on",
         "graph":{"nodes":[
             {"id":"source","component":"orpheus.builtin.device_in","params":{"channels":2,"sample_rate":48000,"source":"loopback"}},
             matrix_node("expand",32,2),matrix_node("matrix",32,32),matrix_node("contract",2,32),
             {"id":"filter","component":"orpheus.builtin.biquad_bank","params":{"channels":2}},
             {"id":"delay","component":"orpheus.builtin.delay_line","params":{"channels":2,"max_delay_samples":64,"delay_vector_mode":1,"delay_samples":-1,"initial_delays_i32":"0,0"}},
             {"id":"scalar","component":"orpheus.builtin.gain","params":{"channels":2,"gain_mode":0,"smoothing_ms":50}},
             {"id":"sink","component":"orpheus.builtin.device_out","params":{"channels":2,"sample_rate":48000}}],
             "connections":[{"from":a+":out","to":b+":in"} for a,b in zip(
                 ["source","expand","matrix","contract","filter","delay","scalar"],["expand","matrix","contract","filter","delay","scalar","sink"])]}}
    path=tmp_path/"rank2.yaml";path.write_text(yaml.safe_dump(doc),encoding="utf-8")
    registry=Registry([ROOT/"components"]);registry.scan()
    project=ProjectLoader(registry).load(path)
    binding=inspect_model(project,registry,target="win",backend="generated")
    catalog=next(s for s in binding.slots if s["node"]=="matrix" and s["slot"]=="matrix")
    assert catalog["shape"]==[1024] and catalog["catalog_shape"]==[32,32] and catalog["host_candidate"]
    groups=tuple(TuningGroup(name,name,{},(
        TuningEntry(("matrix",),"matrix","f32",(1024,),matrix(32,32,diag)),
        TuningEntry(("filter",),"bq0.coefs","f32",(5,),(a,0.,0.,0.,0.)),
        TuningEntry(("filter",),"bq1.coefs","f32",(5,),(b,0.,0.,0.,0.)),
        TuningEntry(("delay",),"delays_i32","i32",(2,),delays),
        TuningEntry(("scalar",),"gain_db","f32",(),c)))
        for name,diag,a,b,delays,c in [("quiet",(0.5,0.75),0.8,0.5,(0,7),-3.),("louder",(1.25,1.),1.1,0.75,(11,19),3.)])
    package=tmp_path/"profiles.json";package.write_bytes(encode_json(TuningPackage(binding.compatibility,groups)))
    dest=tmp_path/"app";export_application(project,registry,ROOT,dest,TEMPLATE,[package])
    build=dest/"build"
    for args in (["cmake","-S",str(dest),"-B",str(build),"-G","Ninja","-DCMAKE_BUILD_TYPE=Release","-DORPHEUS_BUILD_QT_APP=OFF"],
                 ["cmake","--build",str(build),"--target","orpheus_app_verify","--parallel","4"]):
        result=run_cmake_with_msvc_env(args,cwd=tmp_path,build_dir=ROOT/"build")
        assert result.returncode==0,result.stdout+result.stderr
    result=subprocess.run([str(build/"application/orpheus_app_verify.exe"),str(dest/"application/profiles.ophtune")],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert "HOT PASS: 5 live Data IDs" in result.stdout,result.stdout
    assert "HOT BANKS single=0 double=4" in result.stdout
    assert "HOT BULK ROLLBACK PASS" in result.stdout and "HOT PENDING REJECTION PASS" in result.stdout
    rms=[float(x.split()[2]) for x in result.stdout.splitlines() if x.startswith("STEADY RMS")]
    hot=float(next(x for x in result.stdout.splitlines() if x.startswith("HOT RMS")).split()[2])
    ratio=((1.25**2+1.**2)/(0.5**2+0.75**2))**0.5*(1.1*0.75)/(0.8*0.5)*10**(6/20)
    assert rms[1]/rms[0]==pytest.approx(ratio,rel=.015)
    assert hot==pytest.approx(rms[1],rel=.015)


@pytest.mark.parametrize("template_id",[NATIVE,TEMPLATE])
def test_editor_application_export(tmp_path,template_id):
    import io, json, uuid, zipfile
    from editor_client import EditorClient
    from orpheus_core.server.app import create_app
    name="app_template_"+uuid.uuid4().hex[:8]
    with EditorClient(create_app(ROOT)) as c:
        assert c.post("/api/projects",json={"name":name,"from_example":"17_stereo_clarity_pro"}).status_code==201
        try:
            url=f"/api/projects/{name}"
            before=c.get(url)
            revision=before.headers["etag"]
            templates=c.get("/api/application-templates").json()
            assert templates[0]["id"]==NATIVE
            assert any(t["id"]==TEMPLATE for t in templates)
            endpoint=url+"/application-export"
            params={"template":template_id,"revision":revision,"kind":"source","product_name":"StereoClarity"}
            data=(EXAMPLE.parent/"application_profiles.json").read_bytes()
            bad=c.post(endpoint,params={**params,"revision":"wrong"})
            assert bad.status_code==409
            result=c.post(endpoint,params=params,files=[("files",("profiles.json",data,"application/json"))])
            assert result.status_code==200,result.text[:1000] if result.status_code!=200 else ""
            with zipfile.ZipFile(io.BytesIO(result.content)) as z:
                assert "application/profiles.ophtune" in z.namelist()
                assert json.loads(z.read("application_manifest.json"))["product_name"]=="StereoClarity"
                assert json.loads(z.read("application_manifest.json"))["id"]==template_id
            after=c.get(url)
            assert after.headers["etag"]==revision and after.json()==before.json()
        finally:c.delete(url)

@pytest.mark.parametrize("template_id",[NATIVE,TEMPLATE])
def test_editor_application_release(tmp_path,template_id):
    import io, json, uuid, zipfile
    from editor_client import EditorClient
    from orpheus_core.server.app import create_app
    from orpheus_core.app_templates import list_templates
    if not next(t for t in list_templates(ROOT) if t["id"]==template_id)["build_ready"]:
        pytest.skip("Windows template build tools not installed")
    name="app_release_"+uuid.uuid4().hex[:8]
    with EditorClient(create_app(ROOT)) as c:
        assert c.post("/api/projects",json={"name":name,"from_example":"17_stereo_clarity_pro"}).status_code==201
        url=f"/api/projects/{name}"
        try:
            revision=c.get(url).headers["etag"]
            data=(EXAMPLE.parent/"application_profiles.json").read_bytes()
            result=c.post(url+"/application-export",params={"template":template_id,"kind":"release","revision":revision,"embed_profiles":True},files=[("files",("profile.json",data,"application/json"))])
            assert result.status_code==200,result.text[:1000] if result.status_code!=200 else ""
            with zipfile.ZipFile(io.BytesIO(result.content)) as z:
                members=z.namelist()
                assert "orpheus_audio_processor.exe" in members
                assert ("plugins/platforms/qwindows.dll" in members)==(template_id==TEMPLATE)
                assert "profiles.ophtune" not in members
                manifest=json.loads(z.read("application_manifest.json"))
                assert not manifest["generated_source_only"] and manifest["profiles_storage"]=="embedded"
                assert manifest["id"]==template_id
            assert c.get(url).headers["etag"]==revision
        finally:c.delete(url)


def read_windows_rcdata(executable):
    """Map the EXE as data, not executable code; read resource 101 verbatim."""
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    signatures=[
        ("LoadLibraryExW",[wintypes.LPCWSTR,wintypes.HANDLE,wintypes.DWORD],wintypes.HMODULE),
        ("FindResourceW",[wintypes.HMODULE,ctypes.c_void_p,ctypes.c_void_p],wintypes.HANDLE),
        ("SizeofResource",[wintypes.HMODULE,wintypes.HANDLE],wintypes.DWORD),
        ("LoadResource",[wintypes.HMODULE,wintypes.HANDLE],wintypes.HANDLE),
        ("LockResource",[wintypes.HANDLE],ctypes.c_void_p),
        ("FreeLibrary",[wintypes.HMODULE],wintypes.BOOL),
    ]
    for name,args,result in signatures:
        fn=getattr(kernel,name)
        fn.argtypes=args;fn.restype=result
    module=kernel.LoadLibraryExW(str(executable),None,2)
    assert module
    try:
        resource=kernel.FindResourceW(module,101,10)
        assert resource
        size=kernel.SizeofResource(module,resource)
        pointer=kernel.LockResource(kernel.LoadResource(module,resource))
        assert size and pointer
        return ctypes.string_at(pointer,size)
    finally:
        kernel.FreeLibrary(module)


def test_native_release_profiles_no_qt(tmp_path,monkeypatch):
    import hashlib, json
    import orpheus_core.app_templates as apps
    if not apps.windows_build_ready():
        pytest.skip("Windows MSVC SDK/CMake/Ninja not installed")
    project,registry=gain_fixture(tmp_path)
    binding=inspect_model(project,registry,target="win",backend="generated")
    groups=tuple(TuningGroup(name,name,{},(TuningEntry(("gain",),"gains","f32",(2,),vals),))
                 for name,vals in [("half",(0.5,0.5)),("double",(2.,2.))])
    package=tmp_path/"profiles.json";package.write_bytes(encode_json(TuningPackage(binding.compatibility,groups)))
    dest=tmp_path/"native"; qt=tmp_path/"qt"
    export_application(project,registry,ROOT,dest,NATIVE,[package],product_name="\u97f3\u9891 Audio")
    export_application(project,registry,ROOT,qt,TEMPLATE,[package],product_name="\u97f3\u9891 Audio")
    shared=ROOT/"orpheus_core/orpheus_core/templates/win_audio_processor_common"
    for p in shared.iterdir():
        if p.is_file():
            assert (dest/"application"/p.name).read_bytes()==(qt/"application"/p.name).read_bytes()==p.read_bytes()
    assert (dest/"application/main.cpp").read_bytes()!=(qt/"application/main.cpp").read_bytes()
    assert (dest/"application/binding.inc").read_bytes()==(qt/"application/binding.inc").read_bytes()
    assert (dest/"application/profiles.ophtune").read_bytes()==(qt/"application/profiles.ophtune").read_bytes()
    def forbidden_qt(*args): raise AssertionError("native export must not probe Qt")
    monkeypatch.setattr(apps,"discover_qt",forbidden_qt)
    reports=[]
    for embed in (False,True):
        release=apps.build_application(dest,ROOT,embed=embed)
        m=json.loads((release/"application_manifest.json").read_text(encoding="utf8"))
        assert m["id"]==NATIVE and m["product_name"]=="\u97f3\u9891 Audio" and not m["generated_source_only"]
        assert m["profiles_storage"]==("embedded" if embed else "file")
        assert (release/"profiles.ophtune").exists()!=embed
        exe=release/"orpheus_audio_processor.exe"
        if embed:
            assert read_windows_rcdata(exe)==(dest/"application/profiles.ophtune").read_bytes()
        else:
            import shutil
            no_profiles=tmp_path/"no-profiles"
            no_profiles.mkdir()
            shutil.copy2(exe,no_profiles/exe.name)
            report=no_profiles/"smoke.txt"
            result=subprocess.run([str(no_profiles/exe.name),"--smoke-test",str(report)],capture_output=True,timeout=30)
            assert result.returncode==0 and "Profiles: 2" in report.read_text(encoding="utf8")
        assert not any("qt" in p.name.lower() or p.name.lower()=="qwindows.dll" for p in release.rglob("*"))
        assert {a["path"] for a in m["artifacts"]}=={p.relative_to(release).as_posix() for p in release.rglob("*") if p.is_file() and p.name!="application_manifest.json"}
        for a in m["artifacts"]:
            data=(release/a["path"]).read_bytes()
            assert a["size"]==len(data) and a["sha256"]==hashlib.sha256(data).hexdigest()
        # Exercise Unicode executable directory and report path, including the
        # relative lookup used by external tuning packages.
        installation=release.with_name(release.name+" \u5b89\u88c5")
        release.rename(installation)
        release=installation
        report=release/"verify.txt"
        result=subprocess.run([str(release/"orpheus_audio_processor.exe"),"--verify-tuning",str(report)],capture_output=True,timeout=30)
        assert result.returncode==0,(result.stdout,result.stderr,report.read_text(errors="replace") if report.exists() else None)
        reports.append(report.read_text(encoding="utf8"))
        smoke=release/"smoke.txt"
        result=subprocess.run([str(release/"orpheus_audio_processor.exe"),"--smoke-test",str(smoke)],capture_output=True,timeout=30)
        assert result.returncode==0,(result.stdout,result.stderr,smoke.read_text(errors="replace") if smoke.exists() else None)
        assert "PASS" in smoke.read_text(encoding="utf8")
    assert reports[0]==reports[1]
    assert "HOT PASS: 1 live Data IDs" in reports[0]


def test_native_readiness_independent_of_qt(monkeypatch):
    import orpheus_core.app_templates as apps
    monkeypatch.setattr(apps,"windows_build_ready",lambda:True)
    monkeypatch.setattr(apps,"discover_qt",lambda root:None)
    listed=apps.list_templates(ROOT)
    assert listed[0]["id"]==NATIVE and listed[0]["build_ready"]
    assert listed[1]["id"]==TEMPLATE and not listed[1]["build_ready"]
    assert all("Qt" not in r for r in listed[0]["build_requirements"])
