/**
 * 可插拔参数控件包：在这里 import 即完成注册（副作用），
 * 新增控件 = 在 widgetExtras/ 下新建文件并在本文件补一行 import。
 * 每个控件自包含渲染逻辑，通过 registerWidget 的 name（manifest 显式引用）
 * 或 matches(schema, ctx) 谓词（零配置自动适配）接入，详见 widgetRegistry.js。
 */
import './segmented';
import './nSelect';
