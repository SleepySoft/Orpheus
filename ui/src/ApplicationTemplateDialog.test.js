import React, {act} from 'react';
import {createRoot} from 'react-dom/client';
import ApplicationTemplateDialog from './ApplicationTemplateDialog';
import * as api from './api';
jest.mock('./api',()=>({listApplicationTemplates:jest.fn(),exportApplication:jest.fn(),errorDetail:e=>e.message}));
const template={id:'win.qt.audio_processor',name:'Windows Audio Processor (Qt)',platform:'win',architecture:'x86_64',io_boundary:'model_io',build_ready:true};
let container,root;
beforeEach(()=>{global.IS_REACT_ACT_ENVIRONMENT=true;container=document.createElement('div');document.body.append(container);root=createRoot(container);jest.clearAllMocks();});
afterEach(()=>{act(()=>root.unmount());container.remove();});
const render=async(blocked='')=>{await act(async()=>root.render(<ApplicationTemplateDialog project="test" productName="StereoClarity" revision="rev" blocked={blocked} onClose={jest.fn()}/>));};
const button=()=>document.querySelector('.tuning-dialog footer button');
test('uses selected platform template and exact saved revision to request release',async()=>{
  api.listApplicationTemplates.mockResolvedValue([template]);
  api.exportApplication.mockRejectedValue(new Error('test error'));
  await render();
  expect(document.querySelectorAll('input[type=radio]')[1].checked).toBe(true);
  await act(async()=>button().click());
  expect(api.exportApplication).toHaveBeenCalledWith('test',{template:template.id,revision:'rev',kind:'release',product_name:'StereoClarity',embed_profiles:false},[]);
  expect(document.querySelector('[role=alert]').textContent).toContain('test error');
});
test('missing SDK offers only source; dirty project cannot export',async()=>{
  api.listApplicationTemplates.mockResolvedValue([{...template,build_ready:false}]);
  await render('save first');
  expect(document.querySelectorAll('input[type=radio]')[0].checked).toBe(true);
  expect(document.querySelectorAll('input[type=radio]')[1].disabled).toBe(true);
  expect(button().disabled).toBe(true);
  expect(api.exportApplication).not.toHaveBeenCalled();
});

test('native Win32 is selected first, and Qt remains individually selectable',async()=>{
  const native={...template,id:'win.native.audio_processor',name:'Windows Audio Processor (Win32)',ui_backend:'win32',build_requirements:['MSVC x64','Windows SDK','CMake','Ninja']};
  api.listApplicationTemplates.mockResolvedValue([native,{...template,ui_backend:'qt',build_ready:false,build_requirements:['Qt 6.5+ MSVC x64']}]);
  api.exportApplication.mockRejectedValue(new Error('test error'));
  await render();
  const select=document.querySelector('.tuning-dialog select');
  expect(select.value).toBe(native.id);
  expect(document.querySelectorAll('input[type=radio]')[1].checked).toBe(true);
  await act(async()=>button().click());
  expect(api.exportApplication).toHaveBeenCalledWith('test',{template:native.id,revision:'rev',kind:'release',product_name:'StereoClarity',embed_profiles:false},[]);
  await act(async()=>{select.value=template.id;select.dispatchEvent(new Event('change',{bubbles:true}));});
  expect(document.querySelectorAll('input[type=radio]')[1].disabled).toBe(true);
  expect(document.querySelectorAll('input[type=radio]')[0].checked).toBe(true);
});
