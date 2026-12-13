import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

// Test the exact pure functions embedded by the Python report builder.
const source=readFileSync(new URL('../build_report.py',import.meta.url),'utf8');
const context=vm.createContext({});
vm.runInContext(source.slice(source.indexOf('function calibrate(entries)'),source.indexOf('function durationLabel(seconds)')),context);
const {calibrate,estimateWorkload}=context;
function sample(duration,cost,time,metadata={}){
 return {duration,result:{error:null,response:{status:'completed'},metadata:{cost_usd:cost,elapsed_seconds:time,requested_model:'model',prompt_sha256:'prompt',requested_provider:'provider',...metadata}}};
}
const entries=[sample(30,0.02,15),sample(90,0.03,30)];

test('rates are weighted by video duration',()=>{
 const basis=calibrate(entries);
 assert.equal(basis.totalMinutes,2);
 assert.equal(basis.costPerMinute,0.025);
 assert.equal(basis.secondsPerMinute,22.5);
 const result=estimateWorkload(basis,10,120);
 assert.equal(result.totalCost,30);
 assert.equal(result.totalSeconds,27000);
 assert.equal(result.filmCost,3);
 assert.equal(result.filmSeconds,2700);
 assert.equal(result.costMin,24);
 assert.equal(result.costMax,48);
});

test('zero films cost zero and take zero total time',()=>{
 const result=estimateWorkload(calibrate(entries),0,120);
 assert.equal(result.totalCost,0);
 assert.equal(result.totalSeconds,0);
});

test('invalid inputs never yield estimates',()=>{
 const basis=calibrate(entries);
 for(const count of [-1,1.5,NaN,Infinity])assert.throws(()=>estimateWorkload(basis,count,120));
 for(const minutes of [0,-5,NaN,Infinity])assert.throws(()=>estimateWorkload(basis,10,minutes));
 assert.throws(()=>estimateWorkload(basis,Number.MAX_SAFE_INTEGER,Number.MAX_VALUE));
});

test('missing metadata and failed requests are excluded, zero cost is retained',()=>{
 const failed=sample(30,1,1);failed.result.error='failed';
 const basis=calibrate([...entries,sample(30,null,10),failed,sample(60,0,10)]);
 assert.equal(basis.samples.length,3);
 assert.equal(basis.totalMinutes,3);
 assert.throws(()=>calibrate([]));
});

test('different models, prompts and requested providers are not pooled',()=>{
 for(const metadata of [{requested_model:'other'},{prompt_sha256:'other'},{requested_provider:'other'}]){
  assert.throws(()=>calibrate([...entries,sample(30,0.01,10,metadata)]));
 }
});
