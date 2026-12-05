"""Unity를 열지 않고 Assets/Scripts·Assets/Editor가 컴파일되는지 확인 (dotnet build).

Unity가 만든 Assembly-CSharp.csproj / Assembly-CSharp-Editor.csproj 의 참조 dll(HintPath)과 define을 읽어
CompileCheck/ 아래에 SDK 스타일 csproj 3개를 만들고 빌드한다:
  RuntimeEditor  = 에디터에서 도는 런타임 스크립트 (UNITY_EDITOR 정의)
  RuntimePlayer  = 플레이어 빌드 조건 (UnityEditor 참조 없음, UNITY_EDITOR 미정의)
  EditorScripts  = Assets/Editor (RuntimeEditor.dll 참조)
실행: python3 unity-virtual-world/Tests~/compile_check.py   (Assembly-CSharp*.csproj가 없으면 Unity에서 한 번 프로젝트를 열어 생성)
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
OUT = os.path.join(HERE, "CompileCheck")
UNITY_APP = os.environ.get("UNITY_EDITOR_APP", "/Applications/Unity/Hub/Editor/6000.4.2f1/Unity.app")
NEWTON = UNITY_APP + "/Contents/Resources/BuildPipeline/Newtonsoft.Json.dll"


def read(name):
    s = open(os.path.join(PROJ, name), encoding="utf-8-sig").read()
    return re.findall(r"<HintPath>([^<]*)</HintPath>", s), re.search(r"<DefineConstants>([^<]*)</DefineConstants>", s).group(1)


def is_editor_dll(p):
    b = os.path.basename(p)
    p = p.replace("/Applications/Unity/Hub/Editor/", "/")
    return ("UnityEditor" in b or ".Editor" in b or ("Editor." in b and "Unity" in b) or "/Editor/" in p
            or "nunit" in b or "Mono.Cecil" in b or "Antlr3" in b or "TestRunner" in b)


def write_proj(name, src_glob, hints, defs, extra_refs=()):
    seen, refs = set(), []
    for h in list(hints) + list(extra_refs):
        b = os.path.basename(h)
        if b in seen or b == "Newtonsoft.Json.dll":
            continue
        seen.add(b)
        refs.append(f'    <Reference Include="{os.path.splitext(b)[0]}"><HintPath>{h}</HintPath><Private>false</Private></Reference>')
    refs.append(f'    <Reference Include="Newtonsoft.Json"><HintPath>{NEWTON}</HintPath><Private>false</Private></Reference>')
    xml = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>netstandard2.1</TargetFramework>
    <LangVersion>9.0</LangVersion>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
    <AssemblyName>{name}</AssemblyName>
    <DefineConstants>{defs}</DefineConstants>
    <NoWarn>0169;0649;CS1701;CS1702</NoWarn>
    <GenerateAssemblyInfo>false</GenerateAssemblyInfo>
    <NoStdLib>true</NoStdLib>
    <DisableImplicitFrameworkReferences>true</DisableImplicitFrameworkReferences>
    <NoConfig>true</NoConfig>
    <AddAdditionalExplicitAssemblyReferences>false</AddAdditionalExplicitAssemblyReferences>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="{src_glob}" />
  </ItemGroup>
  <ItemGroup>
{chr(10).join(refs)}
  </ItemGroup>
</Project>
"""
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name + ".csproj")
    open(path, "w", encoding="utf-8").write(xml)
    return path


def main():
    rt_hints, rt_defs = read("Assembly-CSharp.csproj")
    ed_hints, ed_defs = read("Assembly-CSharp-Editor.csproj")
    assets = os.path.join(PROJ, "Assets")
    projects = [
        write_proj("RuntimeEditor", assets + "/Scripts/**/*.cs", rt_hints, rt_defs),
        write_proj("RuntimePlayer", assets + "/Scripts/**/*.cs", [h for h in rt_hints if not is_editor_dll(h)],
                   ";".join(d for d in rt_defs.split(";") if not d.startswith("UNITY_EDITOR"))),
        write_proj("EditorScripts", assets + "/Editor/**/*.cs", ed_hints, ed_defs,
                   extra_refs=[os.path.join(OUT, "RuntimeEditor/bin/Debug/netstandard2.1/RuntimeEditor.dll")]),
    ]
    ok = True
    for p in projects:  # 순서 중요: EditorScripts는 RuntimeEditor.dll을 참조
        r = subprocess.run(["dotnet", "build", p, "-nologo", "-v", "q"], capture_output=True, text=True)
        errors = sorted({l.strip() for l in r.stdout.splitlines() if ": error " in l})
        print(f"{os.path.basename(p)}: {'OK' if r.returncode == 0 else 'FAIL'}")
        for e in errors[:20]:
            print("   ", e)
        ok &= r.returncode == 0
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
