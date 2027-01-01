// SPDX-License-Identifier: Apache-2.0
// A function's structured body as basic blocks: each has plain statements and
// one end, which is `jump`, `branch`, `switch`, `switchtable`, `resume`,
// `return`, `abort` or `unreachable`.
import { refuse } from './read.mjs';

export function blocks(body) {
  const list = [], labels = new Map();
  const fresh = () => { list.push({ code: [], end: null }); return list.length - 1; };
  let at = fresh();
  // Where an `exit` goes: the end of each `block`, or the top of each `loop`.
  const targets = [];
  const end = (terminator) => { list[at].end ??= terminator; };
  const jump = (to) => end(['jump', to]);
  const walk = (statements) => {
    for (const s of statements) {
      switch (s[0]) {
        case 'cond': {
          const then = fresh(), other = fresh(), join = fresh();
          end(['branch', s[1], then, other]);
          at = then; walk(s[2]); jump(join);
          at = other; walk(s[3]); jump(join);
          at = join;
          break;
        }
        case 'switch': case 'switchtable': {
          const arms = s[2].map((arm) => ({ ...arm, block: fresh() }));
          const other = fresh(), join = fresh();
          end([s[0], s[1], arms.map(({ keys, number, block }) => ({ keys, number, block })), other]);
          for (const arm of arms) { at = arm.block; walk(arm.body); jump(join); }
          at = other;
          if (s[0] === 'switch') { walk(s[3]); jump(join); } else end(['unreachable']);
          at = join;
          break;
        }
        case 'block': {
          const after = fresh();
          targets.push(after); walk(s[1]); targets.pop();
          jump(after);
          at = after;
          break;
        }
        case 'loop': {
          const top = fresh(), after = fresh();
          jump(top);
          at = top;
          targets.push(top); walk(s[1]); targets.pop();
          jump(top);
          at = after;
          break;
        }
        case 'exit': {
          const to = targets[targets.length - 1 - s[1]];
          if (to === undefined) refuse('an exit from more blocks than there are');
          jump(to); at = fresh();
          break;
        }
        case 'return': case 'abort': case 'unreachable': end(s); at = fresh(); break;
        case 'resume': end(['resume', s[1], s[2]]); at = fresh(); break;
        case 'label': {
          const here = fresh();
          jump(here); at = here;
          labels.set(s[1], here);
          break;
        }
        case 'storage': list[at].code.push(['storage', s[1], s[2], []]); walk(s[3]); break;
        default: list[at].code.push(s);
      }
    }
  };
  walk(body);
  end(['unreachable']);
  return { blocks: list, labels };
}
