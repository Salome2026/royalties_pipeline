// Local UI fixtures only. Every API request is intercepted before reaching a server.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const { chromium } = require(process.argv[2]);
const url = process.argv[3], output = process.argv[4];
(async () => {
  await fs.mkdir(output, { recursive: true });
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [], unexpected = [], writes = [];
    const artists = ['Aneley', 'Candu Dominguez', 'Dj Plaga', 'G Sony', 'Sofi B'].map((name, index) => ({
      number: 10017 + index, artist_key: name.toLowerCase(), artist_name: name, indyana_percent: 70,
      beneficiaries: [{ name: 'Indyana', percent: 70 }, { name, percent: 30 }],
      has_contract: true, effective_from: '2024-01', is_project: false, is_active: true, notes: 'Nota anterior', version: 1,
      updated_by: 'fixture', updated_at: '2026-01-01',
    }));
    page.on('pageerror', error => errors.push(error.message));
    const allocation = { principal: 'Gusty DJ', principal_percent: 30, indyana_percent: null, participants: [],
      apply_guest_contracts: false, principal_rule: { treatment: 'direct' } };
    const agreement = { id: 'principal', label: 'Contrato principal', commercialization: 'master', allocation_model: 'pools', contract_kind: 'project',
      master_pool_percent: 70, owner_split_mode: 'equal', owners: [{ name: 'Indyana', percent: null }, { name: 'Gusty DJ', percent: null }],
      effective_from: '2026-01-01', effective_until: null, allocation };
    const model = { number: 10016, version: 2, template_type: 'artist', artist_name: 'Gusty DJ', label: 'Gusty DJ', sublabel: 'Master y participaciones', notes: '', is_default: false, agreement };
    const items = ['Solo', 'Con invitado'].map((title, index) => ({ isrc: `ARDL1260000${index + 1}`, title, amount_usd: 100,
      sources: 'fuga', closed: false, version: 0, first_month: '2026-01', last_month: '2026-07' }));
    const details = Object.fromEntries(items.map((item, index) => [item.isrc, { ...item,
      split: { ...structuredClone(allocation), agreements: [{ ...structuredClone(agreement), commercialization: 'pending' }],
        master_type: 'pending', has_contract: null, agreement_confirmed: false, notes: 'Nota individual',
        code_association_overrides: [{ key: '["VIDEO","saved-code","fuga","indy"]', included: false, evidence_signature: 'saved' }] },
      artist_suggestions: { artists: ['Gusty DJ', ...(index ? ['Invitado'] : [])], evidence: [], warnings: [] },
      artist_contracts: [{ artist_name: 'Invitado', is_active: true, version: 1,
        beneficiaries: [{ name: 'Indyana', percent: 50 }, { name: 'Invitado', percent: 50 }] }],
      artist_contract_templates: [model], artist_contract_links_supported: true, first_statement_date: '2026-01-01', statement_income: [],
      pool_contracts_supported: true, distribution_recipients_supported: true }]));
    const guestItem = { ...items[1], isrc: 'ARDL12600003', title: 'Otro master' };
    items.push(guestItem);
    const guest = structuredClone(details['ARDL12600002']);
    Object.assign(guest, guestItem, { artist_contracts: [], artist_suggestions: { artists: ['Otro artista', 'Gusty DJ'], evidence: [], warnings: [] } });
    guest.split.agreements[0] = { ...structuredClone(agreement), owner_split_mode: 'percent', owners: [{ name: 'Indyana', percent: 100 }],
      allocation: { ...structuredClone(allocation), principal: 'Otro artista', principal_percent: 0,
        participants: [{ artist: 'Gusty DJ', percent: 30, internal_contract_indyana_percent: null, rule: { treatment: 'direct' } }] } };
    details[guest.isrc] = guest;
    // Existing saved discard is intentionally present as a blocked informational code, not a new claim.
    await page.route('**/api/**', async route => {
      const request = route.request(), pathname = new URL(request.url()).pathname;
      const reply = body => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
      if (pathname === '/api/session') return reply({ authenticated: true, user: { username: 'fixture', role: 'admin', canEdit: true } });
      if (pathname === '/api/wml') return reply({ enabled: false });
      if (pathname === '/api/master-contract-artists') {
        if (request.method() === 'PUT') {
          const payload = request.postDataJSON(); writes.push({ artist: payload.artist_name, ...payload });
          const artist = artists.find(row => row.artist_name === payload.artist_name);
          assert(artist, 'Only an existing fixture artist may be saved');
          Object.assign(artist, payload, { version: payload.expected_version + 1 });
          return reply(artist);
        }
        return reply({ items: artists });
      }
      if (pathname === '/api/master-contract-templates') {
        if (request.method() === 'PUT') {
          const payload = request.postDataJSON(); writes.push(payload);
          Object.assign(model, payload, { version: payload.expected_version + 1, label: payload.artist_name, sublabel: payload.name });
          return reply(model);
        }
        return reply({ items: [model], source_accounts: [{ source: 'onerpm', account: 'gusty_dj' }, { source: 'fuga', account: 'indy' }] });
      }
      if (pathname === '/api/master-contracts') return reply({ items, total: 3, offset: 0, source_accounts: [], summary: { open: 3, closed: 0 } });
      const match = pathname.match(/^\/api\/master-contracts\/(ARDL1260000[123])(\/associations)?$/);
      if (match) {
        const detail = details[match[1]];
        if (match[2]) return reply({ items: [{ key: '["VIDEO","saved-code","fuga","indy"]', kind: 'VIDEO', code: 'saved-code',
          source: 'fuga', account: 'indy', titles: [], artists: [], isrcs: [], evidence_signature: 'saved', selectable: true,
          automatic: false, requires_review: true }], version: detail.version });
        if (request.method() === 'PUT') {
          const payload = request.postDataJSON(); writes.push({ isrc: detail.isrc, ...payload });
          Object.assign(detail, payload, { version: detail.version + 1, updated_by: 'fixture', updated_at: '2026-11-30' });
        }
        return reply(detail);
      }
      unexpected.push(pathname);
      return route.fulfill({ status: 403, contentType: 'application/json', body: '{"error":"Unconfigured fixture; live request blocked"}' });
    });
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.getByRole('button', { name: 'Contratos', exact: true }).first().click();
    await page.getByRole('button', { name: 'Abiertos', exact: true }).click();
    await page.getByLabel('Seleccionar Solo', { exact: true }).check();
    await page.getByLabel('Seleccionar Con invitado', { exact: true }).check();
    await page.getByRole('button', { name: 'Aplicar contrato a seleccionados', exact: true }).click();
    await page.getByRole('button', { name: 'Aplicar contrato de artista', exact: true }).click();
    await page.getByRole('combobox', { name: 'Contrato de artista', exact: true }).selectOption('10016');
    await page.getByRole('button', { name: 'Revisar aplicación a los seleccionados', exact: true }).click();
    await page.getByText('Listo para guardar y cerrar', { exact: true }).waitFor();
    await page.getByText('Hay un contrato sin reparto completo.', { exact: true }).waitFor();
    await page.screenshot({ path: output + '/bulk-mixed-guests-review.png', fullPage: true });
    assert.equal(writes.length, 0);
    await page.getByRole('button', { name: 'Volver al catálogo', exact: true }).click();
    async function apply(title) {
      await page.getByRole('button', { name: title, exact: true }).click();
      await page.getByRole('button', { name: /Contrato principal.*Por definir/ }).click();
      await page.getByRole('combobox', { name: 'Contrato del artista para completar esta ficha' }).selectOption('10016');
      await page.getByRole('button', { name: 'Aplicar contrato del artista', exact: true }).click();
    }
    await apply('Solo');
    await page.getByRole('button', { name: 'Cerrar reparto', exact: true }).click();
    await page.getByRole('button', { name: 'Reabrir', exact: true }).waitFor();
    assert.equal(writes[0].closed, true);
    assert.equal(writes[0].split.agreements[0].contract_number, 10016);
    assert.equal(writes[0].split.agreements[0].contract_version, 2);
    assert.equal(writes[0].split.notes, 'Nota individual');
    assert.deepEqual(writes[0].split.code_association_overrides, details['ARDL12600001'].split.code_association_overrides);
    await page.screenshot({ path: output + '/solo-35-65.png', fullPage: true });
    await page.getByRole('button', { name: 'Volver al catálogo', exact: true }).click();
    await apply('Con invitado');
    assert.equal(await page.getByRole('button', { name: 'Cerrar reparto', exact: true }).isDisabled(), true);
    const percentages = page.getByRole('spinbutton', { name: '% del ingreso', exact: true });
    assert.equal(await percentages.nth(0).inputValue(), '');
    assert.equal(await percentages.nth(1).inputValue(), '');
    await percentages.nth(0).fill('20'); await percentages.nth(1).fill('10');
    await page.getByRole('combobox', { name: 'Tratamiento', exact: true }).nth(1).selectOption('artist_contract');
    await page.getByRole('button', { name: 'Usar contrato', exact: true }).click();
    await page.getByRole('button', { name: 'Guardar', exact: true }).click();
    await page.getByText('Borrador guardado.', { exact: true }).waitFor();
    const saved = writes[1];
    assert.equal(saved.closed, false);
    assert.equal(saved.split.agreements[0].allocation.participants[0].rule.contract_artist, 'Invitado');
    assert.equal(saved.split.agreements[0].allocation.principal_rule.treatment, 'direct');
    await page.screenshot({ path: output + '/guest-existing-artist-contract.png', fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: output + '/guest-mobile.png', fullPage: true });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole('button', { name: 'Volver al catálogo', exact: true }).click();
    await page.getByRole('button', { name: 'Otro master', exact: true }).click();
    await page.getByRole('button', { name: /Contrato principal.*Master/ }).click();
    await page.getByRole('combobox', { name: 'Tratamiento', exact: true }).nth(1).selectOption('artist_contract');
    await page.getByRole('button', { name: 'Aplicar a esta participación', exact: true }).click();
    await page.getByRole('button', { name: 'Guardar', exact: true }).click();
    await page.getByText('Borrador guardado.', { exact: true }).waitFor();
    const linked = writes[2].split.agreements[0];
    assert.equal(linked.master_pool_percent, 70);
    assert.deepEqual(linked.owners, [{ name: 'Indyana', percent: 100 }]);
    assert.equal(linked.allocation.participants[0].percent, 30);
    assert.equal(linked.allocation.participants[0].rule.contract_number, model.number);
    assert.equal(linked.allocation.participants[0].rule.contract_version, model.version);
    assert.deepEqual(linked.allocation.participants[0].rule.beneficiaries, [{ name: 'Indyana', percent: 35 }, { name: 'Gusty DJ', percent: 65 }]);
    assert.equal(details[guest.isrc].artist_contracts.length, 0);
    await page.screenshot({ path: output + '/same-artist-model-used-in-participation.png', fullPage: true });
    await page.getByRole('button', { name: 'Volver al catálogo', exact: true }).click();
    await page.getByRole('button', { name: 'Contratos de artistas', exact: true }).click();
    await page.getByText('6 contratos', { exact: true }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Master y participaciones', exact: true }).count(), 0);
    await page.screenshot({ path: output + '/unified-artist-library.png', fullPage: true });
    await page.getByRole('button', { name: /10018.*Candu Dominguez/ }).click();
    await page.getByRole('heading', { name: '10018 · Candu Dominguez', exact: true }).waitFor();
    const originalBeneficiaries = structuredClone(artists[1].beneficiaries);
    await page.getByRole('textbox', { name: 'Notas', exact: true }).fill('Nota actualizada en la misma pantalla');
    await page.getByRole('button', { name: 'Guardar contrato', exact: true }).click();
    await page.getByText('Versión 2', { exact: true }).waitFor();
    assert.deepEqual(artists[1].beneficiaries, originalBeneficiaries);
    assert.equal(artists[1].effective_from, '2024-01');
    assert.equal(artists[1].number, 10018);
    await page.screenshot({ path: output + '/existing-artist-same-editor.png', fullPage: true });
    await page.getByRole('button', { name: /10016.*Gusty DJ/ }).click();
    await page.getByRole('combobox', { name: 'Ingresos alcanzados', exact: true }).selectOption('selected');
    await page.getByLabel('FUGA / indy', { exact: true }).check();
    await page.getByRole('button', { name: 'Guardar contrato de artista', exact: true }).click();
    await page.getByText('Versión 3', { exact: true }).waitFor();
    assert.deepEqual(model.source_accounts, [{ source: 'fuga', account: 'indy' }]);
    await page.screenshot({ path: output + '/artist-library-helper.png', fullPage: true });
    await page.getByRole('textbox', { name: 'Buscar artista', exact: true }).fill('10016');
    await page.getByText('1 contratos', { exact: true }).waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: output + '/unified-artist-library-mobile.png', fullPage: true });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole('button', { name: 'Volver a repartos por ISRC', exact: true }).click();
    await page.getByRole('button', { name: 'Otro master', exact: true }).click();
    await page.getByRole('button', { name: /Contrato principal.*Master/ }).click();
    await page.getByRole('button', { name: 'Contrato de Gusty DJ', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: 'Contrato de Gusty DJ', exact: true });
    await dialog.getByRole('heading', { name: 'Contrato 10016 · Gusty DJ', exact: true }).waitFor();
    assert.equal(await dialog.getByRole('button', { name: 'Master y participaciones', exact: true }).count(), 0);
    await page.screenshot({ path: output + '/same-library-from-participation.png', fullPage: true });
    assert.deepEqual(errors, []); assert.deepEqual(unexpected, []); assert.equal(writes.length, 5);
    console.log('UI: Contracts remains primary, solo model closes, guest waits, existing guest artist contract applies, notes/references/associations preserved, desktop/mobile: PASS');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
