import {createOpenSCAD} from 'openscad-wasm';
import fs from 'node:fs';
import path from 'node:path';
let [source,output,...params]=process.argv.slice(2);
let scad=(await createOpenSCAD({print:console.log,printErr:console.warn,noInitialRun:true})).getInstance();
if(source?.startsWith('--')) {scad.callMain([source]);process.exit(0);}
let dir=path.dirname(source);
for(let f of fs.readdirSync(dir).filter(x=>/\.(stl|scad)$/.test(x)))scad.FS.writeFile('/'+f,fs.readFileSync(path.join(dir,f)));
let result=scad.callMain(['-o','/out.stl','--export-format','binstl','--backend=Manifold',...params.flatMap(p=>['-D',p]),'/'+path.basename(source)]);
if(result)process.exit(result);
fs.writeFileSync(output,scad.FS.readFile('/out.stl',{encoding:'binary'}));
