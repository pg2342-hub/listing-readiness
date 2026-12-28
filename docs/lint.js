// Code checks for a Harbor task folder, the same rules as lr/lint.py. Runs in the browser; nothing is uploaded.
(function(){
const REMOTE="(?:https?://|git@)(?!localhost|127\\.0\\.0\\.1|astral\\.sh)";
const NET=new RegExp("[\"']"+REMOTE+"|(?:wget|curl)[^\\n]*\\s"+REMOTE);
function toml(text){ // enough of TOML for section/key presence
 const out={}; let sec="";
 for(const raw of text.split(/\n/)){ const l=raw.trim(); if(!l||l.startsWith("#"))continue;
  const m=l.match(/^\[\[?([^\]]+)\]\]?$/); if(m){sec=m[1].trim();out[sec]=out[sec]||{};continue;}
  const kv=l.match(/^([A-Za-z0-9_-]+)\s*=\s*(.*)$/); if(kv){(out[sec]=out[sec]||{})[kv[1]]=kv[2];}
 } return out;
}
function unpinned(args){
 const toks=args.split(/\s+/).filter(t=>t&&(!t.startsWith("-")||t==="-e")); const out=[]; let e=false;
 for(const t of toks){ if(t==="-e"){e=true;continue;}
  if(e||t==="."||t==="./"){out.push("local package");e=false;continue;}
  if(t.startsWith("-r")||t.startsWith("http")||t.includes("==")||/\.(whl|txt)$/.test(t))continue; out.push(t);}
 return out;
}
function lintFiles(files){
 const f=[]; const add=(level,kind,text,file)=>f.push(file?{level,kind,text,file}:{level,kind,text});
 if(!(files["instruction.md"]||"").trim())add("block","structure","instruction.md is missing or empty.");
 let meta={};
 if(!("task.toml" in files))add("block","structure","task.toml is missing.");
 else{ meta=toml(files["task.toml"]);
  for(const [s,k] of [["metadata","difficulty"],["metadata","category"],["verifier","timeout_sec"],["agent","timeout_sec"]])
   if(!(meta[s]&&k in meta[s]))add("block","structure",`task.toml has no [${s}] ${k}.`,"task.toml"); }
 if(!("environment/Dockerfile" in files)&&!(meta.environment&&meta.environment.docker_image))add("block","structure","No environment/Dockerfile and no docker_image in task.toml.");
 const ts=files["tests/test.sh"];
 if(ts===undefined)add("block","structure","tests/test.sh is missing.");
 else if(!ts.includes("reward"))add("block","structure","tests/test.sh never writes a reward file, so the run cannot be scored.","tests/test.sh");
 if(!("solution/solve.sh" in files))add("block","structure","solution/solve.sh is missing, so nobody can confirm the task is solvable.");
 for(const [path,text] of Object.entries(files)){
  if(!(path.startsWith("solution/")||path.startsWith("tests/")))continue;
  for(const m of text.matchAll(/\bpip3?\s+install\b([^\n;&|]*)/g)){
   const loose=unpinned(m[1]); const local=loose.filter(x=>x==="local package"); const named=[...new Set(loose.filter(x=>x!=="local package"))].sort();
   if(named.length)add("warn","drift",`Installs ${named.join(", ")} without a pinned version.`,path);
   if(local.length)add("warn","drift","Installs a local package, which pulls its dependencies at whatever versions are current that day.",path);
  }
  const pins=[];
  for(const am of text.matchAll(/\bapt(-get)?\s+install\b/g)){ const block=text.slice(am.index).split(/(?<!\\)\n(?!\s)/)[0]; pins.push(...(block.match(/\b[a-z0-9][a-z0-9.+-]*=\d[^\s\\]*/g)||[])); }
  const up=[...new Set(pins.map(p=>p.replace(/[;,)]+$/,"")))];
  if(up.length)add("warn","drift",`Pins ${up.length} exact package version${up.length>1?"s":""} against a live apt mirror (${up.join(", ")}); the step fails once the mirror moves on.`,path);
  for(const m of text.matchAll(/\bgit\s+clone\b([^\n;&|]*)/g)){
   const after=text.slice(m.index+m[0].length,m.index+m[0].length+200);
   if(new RegExp(REMOTE).test(m[1])&&!m[1].includes("--branch")&&!m[1].includes("-b ")&&!after.includes("checkout"))add("warn","drift","Clones a repository at whatever its default branch holds today.",path);
  }
  if(path.startsWith("tests/")&&path.endsWith(".py")&&NET.test(text))add("warn","drift","The grader downloads code during grading, so the score can change when that code changes.",path);
 }
 const seen=new Set(); return f.filter(x=>{const k=x.text+"|"+(x.file||""); if(seen.has(k))return false; seen.add(k); return true;});
}
const BASE={"instruction.md":"Build the CSV report described below and save it to /app/report.csv.",
 "task.toml":"[metadata]\ndifficulty = \"medium\"\ncategory = \"data-processing\"\n[verifier]\ntimeout_sec = 600.0\n[agent]\ntimeout_sec = 900.0\n[environment]\ndocker_image = \"example/report-task:20261201\"\n",
 "tests/test.sh":"#!/bin/bash\npytest /tests/test_outputs.py && echo 1 > /logs/verifier/reward.txt || echo 0 > /logs/verifier/reward.txt\n",
 "tests/test_outputs.py":"def test_report():\n    assert open('/app/report.csv').read().startswith('date,')\n",
 "solution/solve.sh":"#!/bin/bash\npython3 /solution/make_report.py\n"};
const EXAMPLES={
 drift:{title:"example: report task with drifting installs",files:Object.assign({},BASE,{"solution/solve.sh":"#!/bin/bash\napt-get update && apt-get install -y poppler-utils=24.02.0-1ubuntu9\npip install pandas pdfplumber==0.11.4\ngit clone https://github.com/example/report-helpers.git /opt/helpers\npython3 /solution/make_report.py\n"})},
 noreward:{title:"example: report task with an unscored grader",files:(()=>{const f=Object.assign({},BASE,{"tests/test.sh":"#!/bin/bash\npytest /tests/test_outputs.py\n"});delete f["solution/solve.sh"];return f;})()}
};
window.LR={lintFiles,EXAMPLES};
})();
