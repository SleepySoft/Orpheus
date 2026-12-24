import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import useDeviceInventory from './useDeviceInventory';
import ParamPanel from './ParamPanel';

const deviceSchema = { id:'device', name:'Device', type:'string', widget:'select', options_source:'devices', default:'', update_policy:'restart_required' };
const inId = 'orpheus.builtin.device_in';
const outId = 'orpheus.builtin.device_out';
const mic = { capture:[{name:'Mic'}], playback:[{name:'Speaker'}] };
const changed = { capture:[{name:'New Mic'}], playback:[{name:'New Speaker'}] };
function defer() { let resolve, reject; const promise = new Promise((a,b)=>{resolve=a;reject=b;}); return {promise,resolve,reject}; }
function Panel({ listDevices, component=inId, source='microphone', selected='Mic', onChange }) {
  const { inventory, refresh } = useDeviceInventory(listDevices);
  return <ParamPanel node={{id:'device',data:{component,params:{device:selected,source},parameters:[deviceSchema]}}}
    viewKey="main" tasks={[]} onParamChange={onChange} ctx={{dynamicOptions:{devices:inventory},refreshDevices:refresh}} />;
}
let container, root;
beforeEach(()=>{ global.IS_REACT_ACT_ENVIRONMENT=true; container=document.createElement('div'); document.body.appendChild(container); root=createRoot(container); });
afterEach(()=>{act(()=>root.unmount());container.remove();});
const field=()=>container.querySelector('[data-interface="parameter:device"]');
const values=()=>Array.from(field().querySelectorAll('option')).map(o=>o.value);
const refreshButton=()=>field().querySelector('.device-refresh');

test('real ParamPanel preserves device on source switch, refresh, removal, error and recovery', async () => {
  const first=defer(), second=defer(), fail=defer(), recovery=defer();
  const listDevices=jest.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise).mockReturnValueOnce(fail.promise).mockReturnValueOnce(recovery.promise);
  const onChange=jest.fn();
  const render=async(props={})=>act(async()=>root.render(<Panel listDevices={listDevices} onChange={onChange} {...props}/>));
  await render();
  expect(refreshButton().disabled).toBe(true);
  await act(async()=>first.resolve(mic));
  expect(values()).toEqual(['','Mic']);
  expect(field().querySelector('select').value).toBe('Mic');
  act(()=>refreshButton().click());
  expect(listDevices.mock.calls[1][0].params).toEqual({refresh:1});
  expect(refreshButton().disabled).toBe(true);
  await render({source:'loopback'}); // global inventory follows the current node, not earlier request context
  expect(values()).toEqual(['Mic','','Speaker']);
  await act(async()=>second.resolve(changed));
  expect(values()).toEqual(['Mic','','New Speaker']);
  expect(field().querySelector('select').value).toBe('Mic');
  expect(field().querySelector('option:checked').disabled).toBe(true);
  expect(field().querySelector('.device-option-warning')).not.toBeNull();
  await render({component:outId,selected:'New Speaker'});
  expect(values()).toEqual(['','New Speaker']);
  act(()=>refreshButton().click());
  await act(async()=>fail.reject(new Error('test offline')));
  expect(field().querySelector('[role="alert"]').textContent).toContain('test offline');
  expect(values()).toEqual(['','New Speaker']);
  expect(field().querySelector('select').value).toBe('New Speaker');
  expect(refreshButton().disabled).toBe(false);
  act(()=>refreshButton().click());
  await act(async()=>recovery.resolve(mic));
  expect(field().querySelector('[role="alert"]')).toBeNull();
  expect(field().querySelector('select').value).toBe('New Speaker');
  expect(field().querySelector('option:checked').disabled).toBe(true);
  expect(onChange).not.toHaveBeenCalled();
});

test('unmounted panel aborts in-flight host discovery and late results cannot update next instance', async () => {
  const pending=defer(); const listDevices=jest.fn().mockReturnValue(pending.promise);
  await act(async()=>root.render(<Panel listDevices={listDevices} onChange={jest.fn()}/>));
  const signal=listDevices.mock.calls[0][0].signal;
  act(()=>root.render(null));
  expect(signal.aborted).toBe(true);
  await act(async()=>pending.resolve(changed));
  expect(container.innerHTML).toBe('');
});
