// Stara računala (Windows XP) kao kase u mreži (mreza.py): kartica u panelu Postavke.
// Učitava se iza glavne skripte u kasa.html i koristi njezine pomoćne funkcije (api, esc, toast, MODULI).
// Kartica se pokazuje samo na računalu na kojem radi kasa (server), ne na starim računalima.
(function () {
  const box = document.getElementById('postavke');
  if (!box) return;
  const $id = id => document.getElementById(id);

  function crtajStanje(el, S) {
    const ispis = (t) => '<select data-polje="ispis">' +
      [['pisac', 'pisač kase'], ['preglednik', 'prozor za ispis']].map(([k, n]) =>
        '<option value="' + k + '"' + (t.ispis === k ? ' selected' : '') + '>' + n + '</option>').join('') + '</select>';
    el.innerHTML = '<h2 style="margin-top:0">Stara računala (Windows XP)</h2>' +
      (!S.slusa ? '<p class="upoz"><b>Zatvorite kasu i ponovno je otvorite</b> da bi stara računala mogla doći do nje ' +
        '(Start, Trgovina, Zatvori kasu, pa ikona Kasa). Windows može pitati smije li program u mrežu: odaberite Dopusti (privatna mreža).</p>' : '') +
      '<p class="napomena">Na starom računalu u pregledniku (Supermium) otvorite jednu od adresa ispod, upišite kod i naziv računala. ' +
      'Kod vrijedi za jedno računalo i poslije se sam mijenja. Upute: UPUTE_XP.txt.</p>' +
      '<p>Adresa: ' + (S.adrese.length ? S.adrese.map(a => '<b>' + esc(a) + '</b>').join(' ili ') : '<span class="minus">nema mrežne veze</span>') +
      ' &nbsp; Kod: <b style="font-size:20px;letter-spacing:2px">' + esc(S.kod) + '</b> ' +
      (S.zakljucano ? '<span class="minus">(zaključano zbog krivih kodova)</span> ' : '') +
      '<button class="btn" id="mr-kod">Novi kod</button></p>' +
      (S.terminali.length ? '<div style="overflow-x:auto"><table class="t" style="font-size:13px"><tr><th>Naziv</th><th>Ispis računa</th><th title="Oznaka naplatnog uređaja za fiskalizaciju; prazno = ista kao u postavkama fiskalizacije">Nap. uređaj</th><th>Zadnji put</th><th></th></tr>' +
        S.terminali.map(t => '<tr data-id="' + t.id + '"><td><input data-polje="naziv" value="' + esc(t.naziv) + '" style="width:110px;text-align:left"></td>' +
          '<td>' + ispis(t) + '</td><td><input data-polje="uredjaj" value="' + esc(t.uredjaj) + '" inputmode="numeric" style="width:44px;text-align:left" placeholder="isti"></td>' +
          '<td style="font-size:12px">' + (t.zadnji ? esc(t.zadnji.slice(11)) + '<br>' + esc(t.ip) : 'spojen ' + esc(t.spojen.slice(0, 10))) + '</td>' +
          '<td style="white-space:nowrap"><button class="btn" data-radnja="uredi">Spremi</button> <button class="btn" data-radnja="obrisi">Odspoji</button></td></tr>').join('') + '</table></div>' +
        '<p class="napomena">Ako na više blagajni istovremeno izdajete fiskalne račune, svaka treba svoju oznaku naplatnog uređaja (npr. 2, 3) ' +
        'koju prijavite kao i prvu. Ispis "pisač kase": termalni pisač iz postavki kase (mrežni pisač ili USB pisač utaknut u ovo računalo). ' +
        '"Prozor za ispis": pisač spojen na staro računalo, s njegovim driverom.</p>'
        : '<p class="napomena">Još nijedno računalo nije spojeno.</p>');
    $id('mr-kod').onclick = () => radnja({akcija: 'novi_kod'});
    el.querySelectorAll('tr[data-id] button').forEach(b => b.onclick = () => {
      const tr = b.closest('tr'), polje = k => tr.querySelector('[data-polje="' + k + '"]').value;
      if (b.dataset.radnja === 'obrisi' && !confirm('Odspojiti "' + polje('naziv') + '"? Tamo će trebati ponovno upisati kod.')) return;
      radnja({akcija: b.dataset.radnja, id: +tr.dataset.id, naziv: polje('naziv'), ispis: polje('ispis'), uredjaj: polje('uredjaj')});
    });
  }

  async function radnja(p) {
    const el = $id('mr-kartica');
    try { crtajStanje(el, await api('/api/mreza', p)); toast('Spremljeno'); } catch (e) { toast(e.message, true); }
  }

  async function crtaj() {
    const el = $id('mr-kartica');
    if (!el) return;
    try { crtajStanje(el, await api('/api/mreza')); } catch (e) { el.innerHTML = '<p class="minus">' + esc(e.message) + '</p>'; }
  }

  // panel Postavke se crta iznova kod svakog otvaranja: dodaj karticu kad se pojavi
  new MutationObserver(() => {
    if (!MODULI.stara_racunala || TERMINAL || box.hidden || $id('mr-kartica')) return;
    const spremi = $id('p-spremi');
    if (!spremi) return;
    const k = document.createElement('div');
    k.id = 'mr-kartica';
    k.style.cssText = 'border-top:1px solid var(--line);margin-top:12px;padding-top:8px';
    spremi.closest('.red').before(k);
    crtaj();
  }).observe(box, {childList: true, attributes: true, attributeFilter: ['hidden']});
})();
