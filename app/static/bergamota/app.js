{
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pad = n => String(n).padStart(2, '0');
const iso = d => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
const hoje = () => iso(new Date());
const D = s => { const [a, m, d] = s.split('-').map(Number); return new Date(a, m - 1, d, 12); };
const dif = (a, b) => Math.round((D(b) - D(a)) / 864e5);
const br = s => s.split('-').reverse().join('/');
const num = n => Number(n).toLocaleString('pt-BR');
const okDate = s => /^\d{4}-\d\d-\d\d$/.test(s || '');

// ---------- dados ----------
const S = { dog: {}, social: {}, logs: [], weights: [], health: [], days: {} };
const pronto = new Set();
const SRV = location.pathname.startsWith('/bergamota'); // no servidor da Tafona; fora dele é artefato do Claude
let db = null, conectado = false, aba = 'hoje', sub = null;
const COLS = ['dog', 'logs', 'weights', 'health', 'days'];
const aplica = (c, docs) => {
  if (c === 'dog') { S.dog = docs.find(d => d.id === 'perfil') || {}; S.social = (docs.find(d => d.id === 'social') || {}).itens || {}; }
  else if (c === 'days') S.days = Object.fromEntries(docs.map(d => [d.id, d]));
  else S[c] = docs;
};
let tmsg;
const aviso = t => { const m = $('#msg'); ($('#d').open ? $('#d') : document.body).append(m); m.textContent = t; m.hidden = false; clearTimeout(tmsg); tmsg = setTimeout(() => m.hidden = true, 3500); };
const pode = c => { if (db && pronto.has(c)) return true; aviso(conectado && !db ? 'Sem conexão com os dados. Verifique a internet e abra de novo.' : 'Ainda carregando. Tente de novo em instantes.'); return false; };
async function grava(col, id, data) {
  if (!pode(col)) return false;
  try { await db.doc(col + '/' + id).set(data); return true; } catch (e) { aviso('Não salvou. Verifique a internet e tente de novo.'); return false; }
}
async function apaga(col, id) {
  if (!pode(col)) return false;
  try { await db.doc(col + '/' + id).delete(); return true; } catch (e) { aviso('Não apagou. Verifique a internet e tente de novo.'); return false; }
}
const novoId = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
const limpo = o => { const c = { ...o }; delete c.id; return c; };

// ---------- cálculo ----------
const nome = () => S.dog.nome || 'Bergamota';
const dias = () => okDate(S.dog.nasc) ? Math.max(0, dif(S.dog.nasc, hoje())) : null;
const fase = () => { const d = dias(); return d == null ? FASES[0] : FASES.find(f => d >= f.de && d < f.ate); };
const idadeTxt = () => { const d = dias(); if (d == null) return ''; if (d < 112) { const s = Math.floor(d / 7), r = d % 7; return s + ' semanas' + (r ? ' e ' + r + (r > 1 ? ' dias' : ' dia') : ''); } const n = D(S.dog.nasc), h = new Date(); let m = (h.getFullYear() - n.getFullYear()) * 12 + h.getMonth() - n.getMonth(); if (h.getDate() < n.getDate()) m--; const a = Math.floor(m / 12), r = m % 12; return a ? a + (a > 1 ? ' anos' : ' ano') + (r ? ' e ' + r + (r > 1 ? ' meses' : ' mês') : '') : m + ' meses'; };
const pal = k => (S.dog.palavras || {})[k] || CMDS.find(c => c.k === k).w;
const W = s => esc(s).replace(/\{(\w+)\}/g, (_, k) => '<b>' + esc(pal(k)) + '</b>');
const logsDe = id => S.logs.filter(l => l.aula === id);
const pontos = id => Math.min(3, new Set(logsDe(id).filter(l => l.nota === 3).map(l => l.data)).size);
const ultimo = id => logsDe(id).reduce((a, l) => l.ts > (a ? a.ts : 0) ? l : a, null);
const sabe = id => pontos(id) >= 3;
const PRE = ['aqui', 'deita', 'fica', 'chega', 'deixa'];
const faltaPre = () => { const f = PRE.filter(i => !sabe(i)).map(i => AULAS.find(a => a.id === i).t); if (S.health.some(h => h.tipo === 'vacina' && !h.feito)) f.push('Completar as vacinas'); return f; };
const liberada = a => !FASES[a.f - 1].reb || !faltaPre().length;
function treinosHoje() {
  const f = fase().n, h = hoje(), ja = [...new Set(S.logs.filter(l => l.data === h).map(l => l.aula))].map(i => AULAS.find(a => a.id === i)).filter(Boolean);
  const pool = AULAS.filter(a => a.f <= f && liberada(a) && !ja.includes(a));
  const novos = pool.filter(a => !sabe(a.id)).sort((a, b) => (ultimo(a.id)?.ts || 0) - (ultimo(b.id)?.ts || 0) || a.f - b.f);
  const rev = pool.filter(a => sabe(a.id)).sort((a, b) => ultimo(a.id).ts - ultimo(b.id).ts);
  const falta = Math.max(0, 3 + ((S.days[h] || {}).extra || 0) - ja.length), out = novos.slice(0, rev.length && falta > 1 ? falta - 1 : falta);
  return { ja, fazer: [...out, ...rev.slice(0, falta - out.length)] };
}
const pesos = () => [...S.weights].sort((a, b) => a.data < b.data ? -1 : 1);
const refeicoes = () => { const d = dias() || 0; return d < 90 ? 4 : d < 180 ? 3 : 2; };
function racao() {
  const p = pesos().at(-1), d = dias(); if (!p || d == null) return null;
  const kcal = S.dog.kcal || 3800, fator = d < 120 ? 3 : d < 365 ? 2 : 1.8;
  const g = Math.round(70 * Math.pow(p.kg, .75) * fator / (kcal / 1000) / 5) * 5;
  return { g, n: refeicoes(), cada: Math.round(g / refeicoes()), kg: p.kg, velho: pesoVelho() };
}
// o Mau não mora na fazenda: o app gira em torno dos dias em que ele está com o cão
const diaDoc = () => S.days[hoje()] || {};
const comEle = () => !!diaDoc().visita || S.logs.some(l => l.data === hoje());
const ultimoTreino = () => S.logs.reduce((m, l) => l.data > m ? l.data : m, '');
const ha = s => { const n = dif(s, hoje()); return n <= 0 ? 'hoje' : n === 1 ? 'ontem' : 'há ' + n + ' dias'; };
const pesoVelho = () => { const p = pesos().at(-1); return !p || dif(p.data, hoje()) >= ((dias() || 0) < 180 ? 15 : 30); };
const visita = () => { const r = [['corpo', 'Revisar o corpo todo: carrapato, orelha, pata e unha'], ['lugar', 'Conferir a casinha, a água e a ração'], ['conversa', 'Perguntar a quem cuida como ele passou']]; if ((dias() || 0) < 180) r.push(['novo', 'Conhecer uma coisa nova, de longe e com comida']); return r; };
function recado() {
  const r = racao(), d = dias() || 0, v = pend().find(h => h.data >= hoje()), L = [];
  L.push(`*Cuidados com o ${nome()}* (${idadeTxt()})`, '');
  L.push(r ? `*Ração:* ${r.g} g por dia, em ${r.n} vezes de ${r.cada} g.${d < 60 ? ' Amolecida com água morna.' : ''} Só ração de filhote, nada de leite nem resto de comida.` : `*Ração:* ${refeicoes()} vezes por dia, só ração de filhote. A quantidade eu te passo.`);
  L.push(`*Água:* limpa, trocada ${d < 180 ? '2 vezes' : '1 vez'} por dia, na sombra.`);
  if (d < 180) L.push('*Xixi:* levar sempre no mesmo lugar ao acordar, depois de comer e depois de brincar.');
  L.push('*Onde fica:* fechado no canil ou na casinha quando não tiver ninguém olhando. Nunca solto com ovelha, gado, galinha, carro ou trator.');
  if (d < 300) L.push('*Não deixar correr atrás de bicho*, nem de brincadeira. Isso estraga o cachorro para o serviço.');
  L.push('*Nunca dar:* vermífugo ou ivermectina de ovelha ou gado (pode matar), víscera crua, osso cozido.');
  if (S.health.some(h => h.tipo === 'vacina' && !h.feito)) L.push('*Vacinas ainda não completas:* não deixar perto de cachorro de fora.');
  L.push(`*Palavras que usamos:* ${['here', 'down', 'stay', 'leave', 'off'].map(k => `${pal(k)} (${{ here: 'vem', down: 'para e baixa', stay: 'não sai', leave: 'solta', off: 'acabou' }[k]})`).join(', ')}. Dizer uma vez só, sem gritar nem bater.`);
  if (v) L.push(`*Próximo:* ${v.titulo}, dia ${br(v.data)}.`);
  L.push('', `*Me liga na hora se:* não comer, ficar molinho, vomitar, tiver diarreia ou se machucar.${S.dog.fone ? ` Veterinário${S.dog.vet ? ' ' + S.dog.vet : ''}: ${S.dog.fone}.` : ''}`);
  return L.join('\n');
}
const pend = () => S.health.filter(h => !h.feito && okDate(h.data)).sort((a, b) => a.data < b.data ? -1 : 1);
const quando = s => { const n = dif(hoje(), s); return n < -1 ? 'atrasado há ' + -n + ' dias' : n === -1 ? 'era ontem' : n === 0 ? 'é hoje' : n === 1 ? 'é amanhã' : 'em ' + n + ' dias'; };
const seq = () => { const s = new Set(S.logs.map(l => l.data)); let d = D(hoje()), n = 0; if (!s.has(iso(d))) d.setDate(d.getDate() - 1); while (s.has(iso(d))) { n++; d.setDate(d.getDate() - 1); } return n; };

// ---------- som ----------
let ac; const audio = () => { ac = ac || new (window.AudioContext || window.webkitAudioContext)(); if (ac.state === 'suspended') ac.resume(); return ac; };
function clique() { const c = audio(); [0, .07].forEach((t, i) => { const b = c.createBuffer(1, 900, c.sampleRate), a = b.getChannelData(0); for (let k = 0; k < 900; k++) a[k] = (Math.random() * 2 - 1) * Math.exp(-k / 70); const s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain(); f.type = 'bandpass'; f.frequency.value = i ? 2600 : 3600; g.gain.value = 3; s.buffer = b; s.connect(f).connect(g).connect(c.destination); s.start(c.currentTime + .005 + t); }); }
let osc; function apita(k) { const c = audio(), n = CMDS.find(x => x.k === k).a; if (!n) return; try { osc && osc.stop(); } catch (e) {} const o = c.createOscillator(), g = c.createGain(); osc = o; let t = c.currentTime + .03; g.gain.setValueAtTime(0, c.currentTime); n.forEach(([a, b, d, p]) => { o.frequency.setValueAtTime(a, t); o.frequency.linearRampToValueAtTime(b, t + d); g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(.35, t + .02); g.gain.setValueAtTime(.35, t + d - .03); g.gain.linearRampToValueAtTime(0, t + d); t += d + p; }); o.connect(g).connect(c.destination); o.start(); o.stop(t + .05); }
const desenhoApito = n => { const tot = n.reduce((s, x) => s + x[2] + x[3], 0), k = 92 / Math.max(1.1, tot), y = f => 26 - (f - 2200) / 1200 * 22; let t = 3; return '<svg width="98" height="30" viewBox="0 0 98 30" aria-hidden="true">' + n.map(([a, b, d, p]) => { const l = `<path d="M${t} ${y(a)}L${t + d * k} ${y(b)}" stroke="currentColor" stroke-width="4" stroke-linecap="round"/>`; t += (d + p) * k; return l; }).join('') + '</svg>'; };

// ---------- telas ----------
const pts = id => `<span class="pt" aria-label="${pontos(id)} de 3 treinos bons">${[0, 1, 2].map(i => `<u class="${i < pontos(id) ? 'on' : ''}"></u>`).join('')}</span>`;
const linhaAula = (a, feito) => `<button class="row" data-a="aula" data-i="${a.id}"><span><b>${esc(a.t)}</b><span class="sm mut">${feito ? 'Feito hoje' : a.m + ' min'}${sabe(a.id) ? ' · aprendido' : ''}</span></span>${pts(a.id)}</button>`;
const TIPOS = [['vermifugo', 'Vermífugo'], ['antipulga', 'Antipulga'], ['vacina', 'Vacina'], ['remedio', 'Remédio'], ['outro', 'Outro']];
const nomeTipo = k => (TIPOS.find(t => t[0] === k) || TIPOS[4])[1];
const REPETE = [[0, 'Não repete'], [15, '15 dias'], [30, '30 dias'], [35, '35 dias'], [90, '3 meses'], [180, '6 meses'], [365, '1 ano']];
const repTxt = n => (REPETE.find(x => x[0] === n) || [0, n + ' dias'])[1];
const soma = (s, n) => { const d = D(s); d.setDate(d.getDate() + n); return iso(d); };
const linhaSaude = h => { const n = dif(hoje(), h.data), ex = [h.dose, h.repete ? 'repete em ' + repTxt(h.repete) : ''].filter(Boolean).map(esc).join(' · '); return `<div class="row"><span><b>${esc(h.titulo)}</b><span class="sm ${!h.feito && n <= 0 ? 'al' : 'mut'}">${h.feito ? 'Feito em ' + br(h.feito) : br(h.data) + ' · ' + quando(h.data)}</span>${ex ? `<span class="sm mut" style="display:block">${ex}</span>` : ''}</span><button class="se" data-a="edSaude" data-i="${esc(h.id)}">Mudar</button><button class="ck ${h.feito ? 'on' : ''}" data-a="okSaude" data-i="${esc(h.id)}" aria-label="${h.feito ? 'Desmarcar' : 'Marcar como feito'}">✓</button></div>`; };
const T = {
  hoje() {
    const t = treinosHoje(), dia = diaDoc().feito || {}, r = racao(), p = pend()[0], u = ultimoTreino(), aqui = comEle(), completo = !t.fazer.length;
    const saude = p && dif(hoje(), p.data) <= 7 ? `<div class="cx"><h3>${esc(p.titulo)}</h3><p class="${dif(hoje(), p.data) <= 0 ? 'al' : ''}">${br(p.data)}, ${quando(p.data)}</p><button class="se" data-a="tab" data-i="saude">Abrir saúde</button></div>` : '';
    const cuida = `<h2>No dia a dia</h2><div class="cx" style="background:#fff"><p>${r ? `Ração: <b>${r.g} g por dia</b>, ${r.n} × ${r.cada} g.${pesoVelho() ? ' <span class="al">Peso antigo.</span>' : ''}` : 'Pese ele para calcular a ração.'} Comida, água e xixi ficam com quem está lá.</p><button class="se" data-a="recado">Recado para quem cuida</button></div>`;
    return (aqui ? `${saude}
    <h2>Treinos desta visita</h2>${t.fazer.map(a => linhaAula(a)).join('')}${t.ja.map(a => linhaAula(a, 1)).join('')}
    <p class="sm mut">${completo ? 'Deixe ele descansar pelo menos meia hora antes de fazer mais.' : 'Um de cada vez, com descanso no meio.'}</p>${completo ? '<button class="se" data-a="maisTreino">Mais um treino</button>' : ''}
    <h2>Aproveite que está aí</h2><div class="row"><span><b>Pesar</b><span class="sm mut">${pesos().at(-1) ? 'Último: ' + num(pesos().at(-1).kg) + ' kg, ' + ha(pesos().at(-1).data) : 'Ainda sem peso'}</span></span><button class="ck ${S.weights.some(w => w.data === hoje()) ? 'on' : ''}" data-a="peso" aria-label="Pesar">✓</button></div>${visita().map(([k, tx]) => `<div class="row"><span><b>${tx}</b></span><button class="ck ${dia[k] ? 'on' : ''}" data-a="rot" data-i="${k}" data-n="1" aria-label="${tx}">✓</button></div>`).join('')}
    ${cuida}` : `<div class="cx" style="background:#fff"><h3>Está com ele agora?</h3><p>${u ? 'Último treino ' + ha(u) + '.' : 'Vocês ainda não treinaram.'} Toque quando chegar, que eu monto os treinos e o que conferir.</p><button class="go w" data-a="cheguei">Estou com ele</button></div>
    ${saude}${cuida}
    <h2>Na próxima visita</h2>${t.fazer.map(a => linhaAula(a)).join('')}<p class="sm mut">Dá para ler os passos antes de ir.</p>`) + `
    <h2>Ferramentas</h2><div class="g2"><button class="se" data-a="clicker">Clicker</button><button class="se" data-a="peso">Anotar peso</button><button class="se" data-a="tab" data-i="cmd">Apito</button>${SRV ? '<button class="se" data-a="mais" data-i="problemas">Problemas</button>' : '<button class="se" data-a="mais" data-i="perguntar">Perguntar</button>'}</div>`;
  },
  plano() {
    const f = fase(), pre = faltaPre();
    return `<h2>Do filhote à lida com gado</h2><p>As idades são guia, não prova. Avance quando ele acertar em 3 dias diferentes.</p>${FASES.map(x => { const as = AULAS.filter(a => a.f === x.n), ok = as.filter(a => sabe(a.id)).length; return `<details ${x === f ? 'open' : ''}><summary>${x.nome}<span class="mut sm" style="display:block;font-weight:400">${x.idade}${x === f ? ' · ele está aqui' : ''} · ${ok} de ${as.length} aprendidos</span><div class="bar"><s style="width:${ok / as.length * 100}%"></s></div></summary><p>${x.resumo}</p>${x.reb && pre.length ? `<div class="cx"><b>Antes de entrar com rebanho falta:</b><ul>${pre.map(p => `<li>${esc(p)}</li>`).join('')}</ul></div>` : ''}${as.map(a => linhaAula(a)).join('')}</details>`; }).join('')}
    <h2>Coisas para conhecer</h2><p>O melhor período vai até umas 16 semanas. Sempre de longe primeiro, com comida e sem forçar. ${Object.keys(S.social).length} de ${SOCIAL.length}.</p>${SOCIAL.map(([k, t]) => `<div class="row"><span><b>${t}</b>${S.social[k] ? `<span class="sm mut">${br(S.social[k])}</span>` : ''}</span><button class="ck ${S.social[k] ? 'on' : ''}" data-a="soc" data-i="${k}" aria-label="${t}">✓</button></div>`).join('')}`;
  },
  cmd() {
    return `<h2>Comandos no campo</h2><p>Toque num comando para ver o que ele faz e ouvir o apito. Você está embaixo, olhando para as ovelhas.</p>
    <svg id="campo" viewBox="0 0 360 300" role="img" aria-label="Campo visto de cima com você, as ovelhas e o cão"><circle cx="180" cy="135" r="92" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="2" stroke-dasharray="5 7"/><g id="lote">${[[0, 0], [-20, 8], [19, 6], [-9, -16], [13, -15], [0, 18]].map(([x, y]) => `<g transform="translate(${x} ${y})"><ellipse rx="11" ry="9" fill="#f6efdf"/><circle cy="8" r="4.5" fill="#1b1512"/></g>`).join('')}</g><g id="cao"><ellipse rx="8" ry="14" fill="#54301f"/><ellipse cy="-13" rx="6" ry="7" fill="#54301f"/><path d="M0-20v10" stroke="#fff" stroke-width="3"/><path d="M-6-6h12" stroke="#fff" stroke-width="4"/><path d="M0 13v11" stroke="#54301f" stroke-width="4" stroke-linecap="round"/></g><g transform="translate(180 280)"><circle r="13" fill="#ffd02e"/><circle r="6" fill="#6b4a1f"/></g><text x="202" y="286" fill="#fff" font-size="15" font-weight="600">você</text></svg>
    <p id="leg" class="cx" style="margin-top:0">Escolha um comando.</p>
    ${CMDS.map(c => `<button class="row" data-a="cmd" data-i="${c.k}"><span><b>${esc(pal(c.k))}</b><span class="sm mut">${c.tr.toLowerCase() === pal(c.k).toLowerCase() ? '' : 'Em inglês: ' + esc(c.tr) + '. '}${c.q}</span></span>${c.a ? desenhoApito(c.a) : ''}</button>`).join('')}
    <p class="sm mut">Não existe apito oficial: cada pastor monta o seu. Estes são um ponto de partida. O importante é todo mundo na fazenda usar as mesmas palavras e os mesmos sons.</p><button class="se" data-a="edCmd">Trocar as palavras</button>`;
  },
  saude() {
    const perto = pend().filter(h => dif(hoje(), h.data) <= 30), longe = pend().filter(h => dif(hoje(), h.data) > 30); // atrasados entram em perto
    const ps = pesos(), r = racao(), fe = S.health.filter(h => h.feito).sort((a, b) => a.feito < b.feito ? 1 : -1), mx = Math.max(1, ...ps.map(p => p.kg));
    return `<h2>Sanidade</h2><p><button class="go w" data-a="edSaude">Registrar sanidade</button></p>${perto.map(linhaSaude).join('') || '<p>Nada para os próximos 30 dias.</p>'}${longe.length ? `<details><summary>Mais adiante (${longe.length})</summary>${longe.map(linhaSaude).join('')}</details>` : ''}${fe.length ? `<details><summary>Já feitos (${fe.length})</summary>${fe.map(linhaSaude).join('')}</details>` : ''}
    <h2>Peso e ração</h2>${r ? `<div class="cx"><div class="big">${r.g} g por dia</div><p>${r.n} refeições de ${r.cada} g, para ${num(r.kg)} kg.${r.velho ? ' <span class="al">Peso antigo: pese de novo.</span>' : ''}</p><p class="sm mut">Estimativa com ração de ${num(S.dog.kcal || 3800)} kcal/kg. A tabela da embalagem e o veterinário valem mais. Você deve sentir as costelas com a mão, sem que elas apareçam.</p></div>` : '<p>Anote o primeiro peso e eu calculo a ração em gramas.</p>'}
    <div class="fx"><button class="go" data-a="peso">Anotar peso</button><button class="se" data-a="edDog">Dados dele</button></div>
    ${ps.slice(-10).reverse().map(p => `<div class="row"><span><b>${num(p.kg)} kg</b><span class="sm mut">${br(p.data)}</span><div class="bar"><s style="width:${p.kg / mx * 100}%"></s></div></span><button class="se" data-a="delPeso" data-i="${esc(p.id)}">Apagar</button></div>`).join('')}
    <h2>Perigos na fazenda</h2>${CUIDADOS.map(([t, x]) => `<details><summary>${t}</summary><p>${x}</p></details>`).join('')}
    <h2>Emergência</h2><div class="cx"><b>Veterinário:</b> ${esc(S.dog.vet) || '________________'}<br><b>Telefone:</b> ${esc(S.dog.fone) || '________________'}<p><button class="se" data-a="edDog">Preencher</button></p></div>`;
  },
  mais() {
    if (sub === 'problemas') return volta('Resolver um problema') + PROBLEMAS.map(([t, pq, ps, nao]) => `<details><summary>${t}</summary><p>${pq}</p><h3>O que fazer</h3><ol>${ps.map(p => `<li>${W(p)}</li>`).join('')}</ol><p><b>Evite.</b> ${W(nao)}</p></details>`).join('');
    if (sub === 'diario') { const l = [...S.logs].sort((a, b) => b.ts - a.ts), nt = { 3: 'Foi bem', 2: 'Mais ou menos', 1: 'Difícil' }; return volta('Diário de treino') + `<p>${l.length} treinos, ${num(Math.round(l.reduce((s, x) => s + (x.seg || 0), 0) / 60))} minutos no total.</p>` + (l.slice(0, 200).map(x => `<div class="row"><span><b>${esc((AULAS.find(a => a.id === x.aula) || {}).t || x.aula)}</b><span class="sm mut">${br(x.data)} · ${nt[x.nota] || ''}${x.cliques ? ' · ' + x.cliques + ' cliques' : ''}</span></span><button class="se" data-a="delLog" data-i="${esc(x.id)}">Apagar</button></div>`).join('') || '<p>O primeiro treino aparece aqui.</p>'); }
    if (sub === 'perguntar') return volta('Perguntar') + `<p>Respostas do Claude, que já sabe a idade, o peso e os treinos dele. Não substitui o veterinário.</p><div class="fx">${PERG.map((p, i) => `<button class="se" data-a="perg" data-n="${i}">${p}</button>`).join('')}</div><div id="chat">${chatHtml()}</div><form id="fp"><label for="q">Outra pergunta</label><input id="q" autocomplete="off" value="${esc(rasc)}"><p><button class="go">Perguntar</button></p></form>`;
    if (sub === 'avisos') { setTimeout(estadoAvisos); return volta('Notificações') + `<div class="cx" id="nst">Verificando…</div><div class="fx"><button class="go" data-a="ligaAvisos" id="nli" hidden>Ativar neste celular</button><button class="se" data-a="testaAvisos" id="nte" hidden>Mandar um teste</button><button class="se" data-a="desligaAvisos" id="nde" hidden>Desligar</button></div><p>Só saúde: vacina, vermífugo e o que mais você cadastrar em Saúde. Chega às 7h, na véspera, no dia e enquanto estiver atrasado.</p><p>O número na bolinha vermelha do ícone é quantos desses estão pendentes. Ele some quando você marca como feito.</p>`; }
    if (sub === 'como') return volta('Como funciona') + `<ol><li><b>Quando estiver com ele, toque em "Estou com ele".</b> Aparecem 3 treinos curtos, escolhidos pela idade e pelo que ele já sabe, e o que conferir na visita. Sobrou tempo? Toque em "Mais um treino".</li><li><b>O dia a dia é de quem mora lá.</b> "Recado para quem cuida" monta a mensagem com ração, água, xixi e o que não pode, pronta para o WhatsApp.</li><li><b>Toque no treino,</b> leia os passos e comece. O botão grande é o clicker: um toque no segundo em que ele acerta, e comida logo depois.</li><li><b>No fim, um toque:</b> foi bem, mais ou menos ou difícil. Com 3 treinos bons em dias diferentes, o exercício conta como aprendido e passa a voltar só para revisão.</li><li><b>Bolinha vermelha em Saúde</b> quer dizer vacina ou vermífugo para amanhã, hoje ou atrasado. Treino e peso não têm bolinha nem aviso. Os avisos do Any.do continuam: se mudar uma data aqui, mude lá também.</li>${SRV ? '<li><b>Aviso no celular às 7h:</b> ative uma vez em Mais, Notificações.</li>' : ''}<li><b>Pese em toda visita,</b> ou peça o peso a quem cuida. A ração em gramas se ajusta sozinha: mande o recado de novo quando mudar.</li><li><b>Deu remédio, vermífugo ou antipulga?</b> Em Saúde, toque em "Registrar sanidade", diga o que deu e em quantos dias repete. A próxima entra sozinha, e de novo cada vez que você marcar como feito.</li><li><b>As aulas com rebanho</b> só entram no treino do dia quando a base e as vacinas estiverem prontas. Dá para ler antes.</li></ol><h3>Para usar melhor</h3><ul><li>Pare enquanto ele ainda quer mais.</li><li>Se marcou "difícil" duas vezes, volte um passo: menos distância, menos distração.</li><li>No iPhone, tire do modo silencioso, senão o clicker e o apito não tocam.</li><li>O apito do app serve para você aprender o som. No campo, use um apito de pastor.</li></ul>`;
    return `<h2>Mais</h2>${[['problemas', 'Resolver um problema', 'Morder calcanhar, correr atrás de carro, fugir para o rebanho'], ['perguntar', 'Perguntar', 'Tire dúvidas sobre o treino dele'], ['diario', 'Diário de treino', 'Tudo o que já foi feito'], ['como', 'Como funciona', 'E como usar melhor'], ...(SRV ? [['avisos', 'Notificações', 'Aviso às 7h e bolinha no ícone']] : [])].filter(x => !(SRV && x[0] === 'perguntar')).map(([k, t, x]) => `<button class="row" data-a="mais" data-i="${k}"><span><b>${t}</b><span class="sm mut">${x}</span></span></button>`).join('')}<button class="row" data-a="edDog"><span><b>Dados dele</b><span class="sm mut">Nome, nascimento, ração, veterinário</span></span></button>`;
  }
};
const volta = t => `<p style="margin-top:14px"><button class="x" data-a="mais" data-i="">Voltar</button></p><h2 style="margin-top:0">${t}</h2>`;
const IC = { hoje: ['Hoje', 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4M9 15l2 2 4-4'], plano: ['Plano', 'M5 20V4l12 4-12 4'], cmd: ['Comandos', 'M4 9h10a5 5 0 1 1-5 5V9M4 9v4h5'], saude: ['Saúde', 'M12 20S4 15 4 9a4 4 0 0 1 8-1 4 4 0 0 1 8 1c0 6-8 11-8 11z'], mais: ['Mais', 'M5 7h14M5 12h14M5 17h14'] };
function desenha() {
  $('#tit').textContent = nome();
  const d = dias(), pr = conectado && !db;
  $('#sub').textContent = pr ? 'Sem conexão com os dados: nada será salvo.' : d == null ? (pronto.has('dog') ? 'Preencha a data de nascimento em Dados dele' : 'Carregando os dados dele…') : idadeTxt();
  const ab = [...document.querySelectorAll('#v details[open]')].map(x => x.querySelector('summary').textContent), era = $('#v').dataset.t, eh = aba + (sub || '');
  if (!COLS.every(c => pronto.has(c)) && !pr) $('#v').innerHTML = '<p style="padding:30px 0">Carregando…</p>';
  else {
    $('#v').innerHTML = T[aba](); cartoes();
    if (era === eh) document.querySelectorAll('#v details').forEach((x, i) => { const t = x.querySelector('summary').firstChild.textContent.replace(/ \(\d+\)$/, ''); x.open = ab.some(s => s.startsWith(t)); });
    $('#v').dataset.t = eh;
    if (aba === 'cmd') poe();
  }
  const am = D(hoje()); am.setDate(am.getDate() + 1);
  const b = { saude: pend().some(h => h.data <= iso(am)) }; // bolinha só para saúde, da véspera em diante
  $('#n').innerHTML = Object.entries(IC).map(([k, [t, p]]) => `<button data-a="tab" data-i="${k}" ${aba === k ? 'aria-current="page"' : ''}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${p}"/></svg>${t}${b[k] ? '<i role="img" aria-label="pendente"></i>' : ''}</button>`).join('');
}
// junta linhas e sanfonas seguidas num cartão branco, como no app das ovelhas
function cartoes() { let c = null; [...$('#v').children].forEach(e => { if (e.matches('.row,details')) { if (!c) { c = document.createElement('div'); c.className = 'card'; e.before(c); } c.append(e); } else c = null; }); }
let fila; const redesenha = () => { clearTimeout(fila); fila = setTimeout(() => { if (document.activeElement?.id === 'q') return; desenha(); }, 30); };

// ---------- figura dos comandos ----------
const P = { f: 0, r: 92, x: null, sy: 0, sx: 0, deit: 0 }; let raf;
function poe() { const c = $('#cao'), l = $('#lote'); if (!c) return; const rad = P.f * Math.PI / 180, ox = 180 + P.sx, oy = 135 + P.sy; let x = ox - P.r * Math.sin(rad), y = oy + P.r * Math.cos(rad); if (P.x != null) { x += (150 - x) * P.x; y += (272 - y) * P.x; } const ang = Math.atan2(oy - y, ox - x) * 180 / Math.PI + 90; c.setAttribute('transform', `translate(${x} ${y}) rotate(${ang}) scale(1 ${P.deit ? .78 : 1})`); l.setAttribute('transform', `translate(${ox} ${oy})`); }
function anima(alvo, ms) { cancelAnimationFrame(raf); const de = { ...P }, t0 = performance.now(); if (matchMedia('(prefers-reduced-motion:reduce)').matches) ms = 1; const q = t => { const k = Math.min(1, Math.max(0, (t - t0) / ms)), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2; for (const i in alvo) P[i] = (de[i] ?? 0) + (alvo[i] - (de[i] ?? 0)) * e; poe(); if (k < 1) raf = requestAnimationFrame(q); }; raf = requestAnimationFrame(q); }
function comando(k) {
  const c = CMDS.find(x => x.k === k); $('#leg').innerHTML = `<b>${esc(pal(k))}.</b> ${c.q}`; apita(k);
  const saiu = P.x > .5; P.deit = 0;
  if (k === 'come' || k === 'away') { if (saiu) { P.f = 0; } anima({ f: P.f + (k === 'come' ? 120 : -120), r: 92, x: 0, sx: 0, sy: 0 }, 1500); }
  else if (k === 'walk' || k === 'steady') { if (saiu) { P.f = 180; P.x = 0; P.r = 92; P.sx = P.sy = 0; } const rad = P.f * Math.PI / 180, s = k === 'walk' ? 26 : 14; anima({ r: k === 'walk' ? 58 : 72, sx: Math.max(-50, Math.min(50, P.sx + s * Math.sin(rad))), sy: Math.max(-40, Math.min(55, P.sy - s * Math.cos(rad))) }, k === 'walk' ? 1200 : 2600); }
  else if (k === 'off' || k === 'here') anima({ x: 1 }, 1300);
  else if (k === 'back') { $('#leg').innerHTML += ' Usado quando ficou um grupo para trás.'; anima({ f: P.f + 180, x: 0, r: 100 }, 1600); }
  else { cancelAnimationFrame(raf); P.deit = 1; poe(); }
  $('#campo').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

// ---------- janelas ----------
const dlg = $('#d'); let sess = null, tic;
const abre = h => { dlg.firstElementChild.innerHTML = `<button class="x" data-a="fecha">Fechar</button>` + h; if (!dlg.open) dlg.showModal(); dlg.scrollTop = 0; };
const fecha = () => { if (dlg.open) dlg.close(); };
dlg.addEventListener('close', () => { clearInterval(tic); sess = null; });
dlg.addEventListener('cancel', e => { if (sess && sess.on) { e.preventDefault(); aviso('Termine o treino ou toque em Fechar.'); } });
function aula(id) {
  const a = AULAS.find(x => x.id === id), l = logsDe(id).sort((x, y) => y.ts - x.ts), rb = FASES[a.f - 1].reb && !liberada(a), cedo = a.f > fase().n;
  const dif2 = l.length > 1 && l[0].nota === 1 && l[1].nota === 1;
  sess = null;
  abre(`<h2 style="margin-top:8px">${esc(a.t)}</h2><p class="mut">${FASES[a.f - 1].nome} · ${a.m} min</p>${rb ? `<div class="cx al">Ainda não é hora de fazer com rebanho. Falta: ${faltaPre().map(esc).join(', ')}.</div>` : cedo ? `<div class="cx">Esta aula é para mais tarde (${FASES[a.f - 1].idade}). Leia à vontade.</div>` : ''}${dif2 ? '<div class="cx"><b>Foi difícil duas vezes seguidas.</b> Volte um passo hoje: menos distância, menos distração e petisco melhor.</div>' : ''}<p>${W(a.pq)}</p><h3>Passo a passo</h3><ol>${a.ps.map(p => `<li>${W(p)}</li>`).join('')}</ol><p><b>Aprendeu quando:</b> ${W(a.ok)}</p><p><b>Erro comum:</b> ${W(a.er)}</p><p style="display:flex;gap:10px;align-items:center">${pts(id)} ${sabe(id) ? 'Aprendido' : pontos(id) + ' de 3 dias bons'}</p>${rb ? '' : `<button class="go w" data-a="treina" data-i="${id}">Começar o treino</button>`}`);
}
const mmss = s => Math.floor(s / 60) + ':' + pad(s % 60);
function treina(id) {
  const a = id && AULAS.find(x => x.id === id); try { audio(); } catch (e) {}
  sess = { id, t0: Date.now(), c: 0, on: !!id }; const s = sess;
  abre(`<h2 style="margin-top:8px">${a ? esc(a.t) : 'Clicker'}</h2><div style="display:flex;gap:28px"><div><div class="big" id="tp">0:00</div><span class="sm mut">${a ? 'meta ' + a.m + ' min' : 'tempo'}</span></div><div><div class="big" id="cq">0</div><span class="sm mut">cliques</span></div></div><button id="clk">Clique</button><p class="sm mut">Um clique quando ele acerta, comida logo em seguida.</p>${a ? `<ol>${a.ps.map(p => `<li>${W(p)}</li>`).join('')}</ol><h3>Terminou? Como foi?</h3><div class="g2" style="grid-template-columns:repeat(3,minmax(0,1fr));margin-top:10px"><button class="se" data-a="nota" data-n="1">Difícil</button><button class="se" data-a="nota" data-n="2">Mais ou menos</button><button class="go" data-a="nota" data-n="3">Foi bem</button></div>` : ''}`);
  $('#clk').addEventListener('click', () => { clique(); s.c++; $('#cq').textContent = s.c; });
  clearInterval(tic); let avisou = false;
  tic = setInterval(() => { const n = Math.floor((Date.now() - s.t0) / 1000), e = $('#tp'); if (!e) return; e.textContent = mmss(n); if (a && !avisou && n >= a.m * 60) { avisou = true; aviso('Deu o tempo. Termine com um acerto fácil.'); } }, 500);
}
const campo = (id, l, v, t = 'text', x = '') => `<label for="${id}">${l}</label><input id="${id}" type="${t}" value="${esc(v)}" ${x}>`;
const A = {
  tab: (i) => { aba = i; sub = null; desenha(); scrollTo(0, 0); },
  mais: (i) => { aba = 'mais'; sub = i || null; desenha(); scrollTo(0, 0); },
  aula, treina, fecha, clicker: () => treina(null), cmd: comando,
  async nota(_, n, b) { const s = sess; if (!s) return; b.disabled = true; const nv = { aula: s.id, data: hoje(), ts: Date.now(), nota: n, seg: Math.min(3600, Math.round((Date.now() - s.t0) / 1000)), cliques: s.c }; const antes = pontos(s.id); if (await grava('logs', novoId(), nv)) { fecha(); aviso(n === 3 ? (antes === 2 && !logsDe(s.id).some(l => l.data === nv.data && l.nota === 3 && l.ts !== nv.ts) ? 'Aprendido! Agora é só revisar.' : 'Boa! Treino salvo.') : n === 2 ? 'Salvo. Amanhã tem mais.' : 'Salvo. Amanhã volte um passo.'); } else b.disabled = false; },
  async cheguei() { if (await grava('days', hoje(), { ...limpo(diaDoc()), visita: true })) scrollTo(0, 0); },
  async maisTreino() { const d = limpo(diaDoc()); await grava('days', hoje(), { ...d, visita: true, extra: Math.max(d.extra || 0, treinosHoje().ja.length - 3) + 1 }); },
  recado() { const t = recado(); abre(`<h2 style="margin-top:8px">Recado para quem cuida</h2><p>Feito com a idade, o peso e as vacinas de hoje. Mande de novo quando a ração mudar.</p><div class="m" id="rec"></div><div class="g2"><a class="go" style="text-align:center;text-decoration:none" href="https://wa.me/?text=${encodeURIComponent(t)}" target="_blank" rel="noopener">Mandar no WhatsApp</a><button class="se" data-a="copiaRecado">Copiar</button></div>`); $('#rec').textContent = t; },
  async copiaRecado() { try { await navigator.clipboard.writeText($('#rec').textContent); aviso('Copiado.'); } catch (e) { aviso('Não consegui copiar. Segure o dedo no texto e copie.'); } },
  async rot(k, n) { const d = limpo(S.days[hoje()] || {}), f = { ...(d.feito || {}) }; f[k] = f[k] === n ? n - 1 : n; await grava('days', hoje(), { ...d, feito: f }); },
  async soc(k) { const i = { ...S.social }; i[k] ? delete i[k] : i[k] = hoje(); await grava('dog', 'social', { itens: i }); },
  async okSaude(i) {
    const h = S.health.find(x => x.id === i); if (!h) return;
    if (h.feito) { // desfaz e tira a repetição que nasceu dele, se ainda não foi feita
      const px = h.prox && S.health.find(x => x.id === h.prox && !x.feito);
      if (await grava('health', i, { ...limpo(h), feito: null, prox: null }) && px) await apaga('health', px.id);
      return;
    }
    if (await gravaFeito(i, limpo(h), hoje())) aviso(h.repete ? 'Feito. Próxima em ' + br(soma(hoje(), h.repete)) + '.' : 'Feito.');
  },
  edSaude(i) {
    if (!pode('health')) return;
    const h = S.health.find(x => x.id === i) || { tipo: 'vermifugo', data: hoje(), feito: hoje(), novo: 1 };
    sf = { id: i || '', tipo: TIPOS.some(t => t[0] === h.tipo) ? h.tipo : 'outro', dei: !!h.feito, rep: h.repete || 0 };
    abre(`<h2 style="margin-top:8px">${i ? 'Mudar' : 'Registrar sanidade'}</h2><form data-f="saude"><label>O que é</label><div class="fx" id="stp"></div>${campo('stt', i ? 'Nome' : 'Produto', i ? h.titulo : '', 'text', 'autocomplete="off" required')}<div class="fx" id="spr" style="margin-top:8px"></div>${campo('sds', 'Dose (se quiser)', h.dose || '', 'text', 'autocomplete="off" placeholder="1 comprimido"')}<label>Já deu?</label><div class="g2" id="sdei"></div>${campo('sdt', 'Dia', h.feito || h.data, 'date', 'required')}<label>Repetir em</label><div class="fx" id="srp"></div>${campo('srd', 'Ou digite os dias', h.repete && !REPETE.some(x => x[0] === h.repete) ? h.repete : '', 'text', 'inputmode="numeric" autocomplete="off"')}<p class="cx" id="spx"></p><p><button class="go w">Salvar</button></p>${i ? `<button type="button" class="se" data-a="delSaude" data-i="${esc(i)}">Apagar</button>` : ''}</form>`);
    pintaSf();
  },
  sfTipo(k) { sf.tipo = k; pintaSf(); },
  sfDei(_, n) { sf.dei = !!n; if (sf.dei && $('#sdt').value > hoje()) $('#sdt').value = hoje(); pintaSf(); },
  sfRep(_, n) { sf.rep = n; $('#srd').value = ''; pintaSf(); },
  sfProd(k) { const u = usados().find(x => x.p === k); $('#stt').value = k; if (u) { $('#sds').value = u.dose || ''; if (u.repete) { sf.rep = u.repete; $('#srd').value = REPETE.some(x => x[0] === u.repete) ? '' : u.repete; } } pintaSf(); },
  async delSaude(i, _, b) { if (!b.dataset.c) { b.dataset.c = 1; b.textContent = 'Toque de novo para apagar'; return; } if (await apaga('health', i)) fecha(); },
  async delPeso(i, _, b) { if (!b.dataset.c) { b.dataset.c = 1; b.textContent = 'Confirmar'; return; } apaga('weights', i); },
  async delLog(i, _, b) { if (!b.dataset.c) { b.dataset.c = 1; b.textContent = 'Confirmar'; return; } apaga('logs', i); },
  peso() { abre(`<h2 style="margin-top:8px">Anotar peso</h2><p>Jeito fácil: suba na balança com ele no colo e desconte o seu peso.</p><form data-f="peso">${campo('pkg', 'Peso em kg', '', 'text', 'inputmode="decimal" required placeholder="3,2"')}${campo('pdt', 'Data', hoje(), 'date', 'required')}<p><button class="go w">Salvar</button></p></form>`); },
  edDog() { if (!pode('dog')) return; const d = S.dog; abre(`<h2 style="margin-top:8px">Dados dele</h2><form data-f="dog">${campo('dn', 'Nome', d.nome || '')}${campo('dd', 'Nascimento', d.nasc || '', 'date', 'required')}${campo('dk', 'Energia da ração (kcal por kg, está na embalagem)', d.kcal || 3800, 'text', 'inputmode="numeric"')}${campo('dv', 'Veterinário', d.vet || '')}${campo('df', 'Telefone do veterinário', d.fone || '', 'tel')}<p><button class="go w">Salvar</button></p></form>`); },
  edCmd() { if (!pode('dog')) return; abre(`<h2 style="margin-top:8px">Palavras de comando</h2><p>Curtas e bem diferentes entre si. Escolha antes de ensinar e não troque depois.</p><form data-f="cmd">${CMDS.map(c => campo('c_' + c.k, esc(c.tr) + ': ' + c.q, pal(c.k))).join('')}<p><button class="go w">Salvar</button></p></form>`); },
  perg: (_, n) => pergunta(PERG[n])
};
// formulário de sanidade
let sf = null;
const usados = () => { const v = new Map(); [...S.health].sort((a, b) => (a.feito || a.data) < (b.feito || b.data) ? 1 : -1).forEach(h => { if (h.produto && h.tipo === sf.tipo && !v.has(h.produto)) v.set(h.produto, { p: h.produto, dose: h.dose, repete: h.repete }); }); return [...v.values()].slice(0, 5); };
const chip = (a, i, n, t, on) => `<button type="button" class="se ${on ? 'on' : ''}" data-a="${a}" data-i="${esc(i)}" data-n="${n}" aria-pressed="${!!on}">${esc(t)}</button>`;
function pintaSf() {
  $('#stp').innerHTML = TIPOS.map(([k, t]) => chip('sfTipo', k, 0, t, sf.tipo === k)).join('');
  $('#spr').innerHTML = sf.id ? '' : usados().map(u => chip('sfProd', u.p, 0, u.p, $('#stt').value === u.p)).join('');
  $('#sdei').innerHTML = chip('sfDei', '', 1, 'Já dei', sf.dei) + chip('sfDei', '', 0, 'Vou dar', !sf.dei);
  $('#srp').innerHTML = REPETE.map(([n, t]) => chip('sfRep', '', n, t, sf.rep === n)).join('');
  const d = $('#sdt').value; $('#spx').textContent = !okDate(d) ? '' : !sf.rep ? (sf.dei ? 'Fica só no histórico, sem próxima dose.' : 'Aviso na véspera e no dia ' + br(d) + '.') : sf.dei ? 'Próxima: ' + br(soma(d, sf.rep)) + '. O aviso chega na véspera.' : 'Dar em ' + br(d) + '. Quando marcar como feito, a próxima entra sozinha, ' + repTxt(sf.rep) + ' depois.';
}
// marca como feito e, se repete, cria (ou acerta) a próxima
async function gravaFeito(id, h, dia) {
  let prox = h.prox || null;
  if (h.repete) {
    const ja = prox && S.health.find(x => x.id === prox);
    if (!ja || !ja.feito) { prox = ja ? prox : novoId(); if (!await grava('health', prox, { tipo: h.tipo, titulo: h.titulo, produto: h.produto || null, dose: h.dose || null, repete: h.repete, data: soma(dia, h.repete), feito: null })) return false; }
  } else if (prox) { const ja = S.health.find(x => x.id === prox); if (ja && !ja.feito && !await apaga('health', prox)) return false; prox = null; }
  return grava('health', id, { ...h, data: h.data || dia, feito: dia, prox });
}
const F = {
  async saude() {
    const id = sf.id, h = S.health.find(x => x.id === id), nome = $('#stt').value.trim(), dia = $('#sdt').value;
    if (!nome) { aviso('Falta o nome do produto.'); return false; }
    if (!okDate(dia)) { aviso('Confira o dia.'); return false; }
    if (sf.dei && dia > hoje()) { aviso('O dia ainda não chegou. Escolha "Vou dar".'); return false; }
    const n = { ...(h ? limpo(h) : { produto: nome }), tipo: sf.tipo, titulo: h ? nome : (sf.tipo === 'outro' ? '' : nomeTipo(sf.tipo) + ' ') + nome, dose: $('#sds').value.trim() || null, repete: sf.rep || null };
    if (sf.dei) return gravaFeito(id || novoId(), { ...n, data: h ? h.data : dia }, dia);
    const px = h && h.prox && S.health.find(x => x.id === h.prox && !x.feito);
    if (!await grava('health', id || novoId(), { ...n, data: dia, feito: null, prox: null })) return false;
    if (px) await apaga('health', px.id);
    return true;
  },
  async peso() { const kg = parseFloat($('#pkg').value.replace(',', '.')); if (!(kg > .2 && kg < 60)) { aviso('Confira o peso em kg, por exemplo 3,2.'); return false; } return grava('weights', novoId(), { kg, data: $('#pdt').value }); },
  async dog() { const k = parseInt($('#dk').value.replace(/\D/g, ''), 10); if (!(k >= 2500 && k <= 5500)) { aviso('A energia costuma ficar entre 3.000 e 4.500 kcal por kg.'); return false; } return grava('dog', 'perfil', { ...limpo(S.dog), nome: $('#dn').value.trim(), nasc: $('#dd').value, kcal: k, vet: $('#dv').value.trim(), fone: $('#df').value.trim() }); },
  async cmd() { const p = {}; CMDS.forEach(c => { p[c.k] = $('#c_' + c.k).value.trim() || c.w; }); if (new Set(Object.values(p).map(x => x.toLowerCase())).size < CMDS.length) { aviso('Há duas palavras iguais. Cada comando precisa da sua.'); return false; } return grava('dog', 'perfil', { ...limpo(S.dog), palavras: p }); }
};

// ---------- perguntar ----------
const PERG = ['O que faço com ele hoje?', 'Ele morde minha mão', 'Quando pode ver as ovelhas?', 'Ele chora à noite', 'Está indo bem para a idade?'];
let chat = [], ocup = false, rasc = '', sample;
const chatHtml = () => chat.map(m => `<div class="m ${m.role === 'user' ? 'eu' : ''}">${esc(m.content)}</div>`).join('');
const contexto = () => { const p = pesos().at(-1), r = racao(); return `Você é um treinador experiente de Border Collie de pastoreio, respondendo ao dono no celular. Responda em português do Brasil, texto simples sem markdown, no máximo 120 palavras, direto, com passos práticos. Use só reforço positivo e controle de acesso ao rebanho; nunca castigo físico ou choque. Se houver sinal de doença, mande ao veterinário; não passe dose de remédio. Lembre da ivermectina de gado ou ovelha se o assunto for vermífugo. Se não souber, diga.
Cão: ${nome()}, Border Collie macho, vai viver em fazenda no Rio Grande do Sul com ovelhas e gado e trabalhar com os dois. O dono não mora lá: treina em visitas, não todo dia, e outra pessoa cuida da rotina. Não proponha tarefas diárias para o dono. Nascido em ${S.dog.nasc || '?'}, hoje ${hoje()}, idade ${idadeTxt()}. Fase: ${fase().nome}. Peso: ${p ? p.kg + ' kg em ' + p.data : 'não anotado'}. Ração calculada: ${r ? r.g + ' g/dia' : 'sem peso'}.
Aprendidos: ${AULAS.filter(a => sabe(a.id)).map(a => a.t).join(', ') || 'nenhum ainda'}. Treinos sugeridos hoje: ${treinosHoje().fazer.map(a => a.t).join(', ') || 'completos'}.
Últimos treinos: ${[...S.logs].sort((a, b) => b.ts - a.ts).slice(0, 12).map(l => l.data + ' ' + l.aula + ' nota ' + l.nota + '/3').join('; ') || 'nenhum'}.
Saúde pendente: ${pend().slice(0, 4).map(h => h.titulo + ' ' + h.data).join('; ') || 'nada'}.
Palavras de comando: ${CMDS.map(c => c.tr + '=' + pal(c.k)).join(', ')}.`; };
async function pergunta(q) {
  if (ocup || !q) return; ocup = true; rasc = ''; const i = $('#q'); if (i) i.value = '';
  chat.push({ role: 'user', content: q }); const m = { role: 'assistant', content: 'Pensando…' }; chat.push(m);
  const pinta = () => { const c = $('#chat'); if (c) c.innerHTML = chatHtml(); }; pinta();
  try {
    sample = sample || await claude.use('sample'); if (!sample) throw { code: 'x' };
    const h = chat.slice(0, -1).filter(x => !x.erro).slice(-8); while (h.length && h[0].role !== 'user') h.shift();
    const r = await sample([{ role: 'user', content: contexto() + '\n\nPergunta: ' + h[0].content }, ...h.slice(1)], { cache: false, onText: ({ text }) => { m.content = text; pinta(); } });
    m.content = r.text;
  } catch (e) { m.erro = true; m.content = e?.code === 'rate_limited' ? 'Muitas perguntas seguidas. Espere um pouco e tente de novo.' : 'Não consegui responder agora. Verifique se você está conectado e se permitiu o uso do Claude neste app.'; }
  ocup = false; pinta();
}

// ---------- eventos ----------
document.addEventListener('click', e => { const b = e.target.closest('[data-a]'); if (!b) return; const n = b.dataset.n ? +b.dataset.n : 0; A[b.dataset.a](b.dataset.i, n, b); });
document.addEventListener('input', e => { if (e.target.id === 'q') rasc = e.target.value; if (e.target.id === 'srd') { const n = parseInt(e.target.value.replace(/\D/g, ''), 10) || 0; sf.rep = Math.min(n, 1500); pintaSf(); } if (e.target.id === 'sdt' && sf && $('#spx')) pintaSf(); });
document.addEventListener('submit', async e => { e.preventDefault(); const f = e.target; if (f.id === 'fp') return pergunta($('#q').value.trim()); const b = f.querySelector('.go'); b.disabled = true; if (await F[f.dataset.f](f)) { fecha(); aviso('Salvo.'); } else b.disabled = false; });
// banco no servidor da Tafona (SQLite), com o mesmo jeito de usar do banco do artefato
async function bancoTafona() {
  const ouv = {}; let D0 = {};
  const pede = async (u, o) => { const r = await fetch('/api/bergamota' + u, o); if (r.status === 401 || r.status === 403) { location.reload(); throw 0; } if (!r.ok) throw r.status; return r.json(); };
  const solta = c => (ouv[c] || []).forEach(f => f({ docs: Object.entries(D0[c] || {}).map(([id, d]) => ({ id, data: () => d })) }));
  const puxa = async () => { D0 = await pede(''); bolinha(); Object.keys(ouv).forEach(solta); };
  await puxa();
  document.addEventListener('visibilitychange', () => { if (!document.hidden) puxa().catch(() => {}); });
  return {
    collection: c => ({ onSnapshot: f => { (ouv[c] = ouv[c] || []).push(f); solta(c); } }),
    doc: p => { const [c, i] = p.split('/'); return {
      set: async d => { await pede('/' + p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(d) }); D0[c][i] = JSON.parse(JSON.stringify(d)); solta(c); bolinha(); },
      delete: async () => { await pede('/' + p, { method: 'DELETE' }); delete D0[c][i]; solta(c); bolinha(); } }; }
  };
}
// notificações e bolinha no ícone (só no servidor da Tafona)
const apiB = async (u, b) => { const r = await fetch('/api/bergamota/' + u, b ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) } : {}); const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.erro || 'falha ' + r.status); return j; };
let tb; const bolinha = () => { if (!SRV || !('setAppBadge' in navigator)) return; clearTimeout(tb); tb = setTimeout(async () => { try { const { pendentes: n } = await apiB('avisos'); await (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()); } catch (e) {} }, 400); };
const regSW = () => 'serviceWorker' in navigator ? navigator.serviceWorker.register('/bergamota/sw.js', { scope: '/bergamota' }) : Promise.reject(new Error('sem suporte'));
const inscricao = async () => { const r = 'serviceWorker' in navigator && await navigator.serviceWorker.getRegistration('/bergamota'); return r && r.pushManager ? r.pushManager.getSubscription() : null; };
async function estadoAvisos() {
  const sup = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window, s = sup ? await inscricao().catch(() => null) : null, e = $('#nst'); if (!e) return;
  e.textContent = !sup ? 'No iPhone, a notificação só funciona pelo ícone. No Safari, toque em compartilhar, Adicionar à Tela de Início, e abra o app por lá.' : Notification.permission === 'denied' ? 'As notificações estão bloqueadas. Libere em Ajustes, Notificações, Bergamota.' : s ? 'Ligadas neste celular.' : 'Desligadas neste celular.';
  $('#nli').hidden = !sup || !!s || Notification.permission === 'denied'; $('#nte').hidden = $('#nde').hidden = !s;
}
Object.assign(A, {
  async ligaAvisos(_, __, b) {
    b.disabled = true;
    try {
      if (await Notification.requestPermission() !== 'granted') throw new Error('permissão negada');
      await regSW(); const reg = await navigator.serviceWorker.ready, { chave } = await apiB('push/chave');
      const k = Uint8Array.from(atob((chave + '==='.slice((chave.length + 3) % 4)).replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
      const s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: k });
      await apiB('push/inscrever', { inscricao: s.toJSON(), aparelho: navigator.userAgent }); aviso('Notificações ligadas.'); bolinha();
    } catch (e) { aviso('Não consegui ligar: ' + e.message); }
    b.disabled = false; estadoAvisos();
  },
  async testaAvisos() { try { const r = await apiB('push/teste', {}); aviso(r.enviados ? 'Teste enviado.' : 'O envio falhou. Tente de novo mais tarde.'); } catch (e) { aviso(e.message); } },
  async desligaAvisos() { try { const s = await inscricao(); if (s) { await apiB('push/sair', { endpoint: s.endpoint }); await s.unsubscribe(); } aviso('Notificações desligadas.'); } catch (e) { aviso('Não consegui desligar: ' + e.message); } estadoAvisos(); }
});
if (SRV) { regSW().catch(() => {}); document.addEventListener('visibilitychange', () => { if (!document.hidden) bolinha(); }); }
let diaAtual = hoje();
document.addEventListener('visibilitychange', () => { if (!document.hidden && hoje() !== diaAtual) { diaAtual = hoje(); redesenha(); } });
desenha();
(async () => {
  try { db = SRV ? await bancoTafona() : window.claude ? await claude.use('db') : null; } catch (e) { db = null; }
  conectado = true;
  if (!db) return desenha();
  COLS.forEach(c => db.collection(c).onSnapshot(s => { aplica(c, s.docs.map(d => ({ ...d.data(), id: d.id }))); if (!(s.metadata?.fromCache && !s.docs.length && (c === 'dog' || c === 'health'))) pronto.add(c); redesenha(); }, () => aviso('Não consegui ler os dados. Feche e abra o app.')));
  setTimeout(() => { if (!COLS.every(c => pronto.has(c))) $('#sub').textContent = 'Demorando para carregar. Verifique a internet.'; }, 12000);
})();
}
