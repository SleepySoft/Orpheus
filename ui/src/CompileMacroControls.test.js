import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import CompileMacroControls, {macroActive, activeDefinitions, visibleForMacro, exclusiveCandidates} from './CompileMacroControls';
import { docToViews, viewsToDoc } from './graphUtils';

const doc={version:'0.1.0',compile_macros:{TEST:{},RECORD:{}},compile_configs:{
 normal:{defines:[]},test:{defines:['TEST']},record:{defines:['RECORD']}},
 active_compile_config:'normal',graph:{nodes:[
 {id:'a',component:'gain',compile_condition:'!TEST'},
 {id:'b',component:'gain',compile_condition:'TEST'},
 {id:'c',component:'gain'}],connections:[{from:'a:out',to:'c:in'},{from:'b:out',to:'c:in'}]}};
const catalog=[{id:'gain',ports:[{id:'in',direction:'input',type:'audio'},{id:'out',direction:'output',type:'audio'}]}];

test('compile selection affects visibility but roundtrip preserves full graph and conditions',()=>{
 const definitions=activeDefinitions(doc);
 expect(macroActive('TEST',definitions)).toBe(false);
 expect(macroActive('!TEST',definitions)).toBe(true);
 expect(visibleForMacro('TEST','effective',doc)).toBe(false);
 expect(visibleForMacro('TEST','all',doc)).toBe(true);
 expect(visibleForMacro('TEST','macro:TEST',doc)).toBe(true);
 expect(visibleForMacro('!TEST','macro:TEST',doc)).toBe(true);
 const {views,subsMeta}=docToViews(doc,catalog);
 const saved=viewsToDoc(views,subsMeta,doc);
 expect(saved.graph.nodes.map(n=>n.compile_condition)).toEqual(['!TEST','TEST',undefined]);
 expect(saved.graph.connections).toHaveLength(2);
 expect(saved.active_compile_config).toBe('normal');
 expect(saved.compile_configs).toEqual(doc.compile_configs);
 expect(visibleForMacro('', 'macro:TEST', {graph:{nodes:[]}})).toBe(true);
});
test('candidate sources must be exclusive under all named configurations',()=>{
 expect(exclusiveCandidates('TEST','!TEST',doc.compile_configs)).toBe(true);
 expect(exclusiveCandidates('TEST','RECORD',doc.compile_configs)).toBe(true);
 expect(exclusiveCandidates('TEST','',doc.compile_configs)).toBe(false);
 expect(exclusiveCandidates('TEST','RECORD',{...doc.compile_configs,both:{defines:['TEST','RECORD']}})).toBe(false);
});
test('macro editor renders saved configuration and selected node condition',()=>{
 const html=renderToStaticMarkup(<CompileMacroControls doc={doc} selectedCount={1} selectedCondition="TEST" viewMode="all"/>);
 expect(html).toContain('normal');
 expect(html).toContain('TEST');
 expect(html).toContain('!TEST');
});
