'use strict';

{
  const parts = {
    readers: {
      x: 0, y: 126, title: 'Readers', kind: 'website, emails, file', style: 'out',
      about: 'Five of the six suppliers come in here: a website, three kinds of email and a dropped file. The scanned list is read by a vision model, or by Tesseract if that isn’t installed.',
      facts: {
        'Starts when': '<code>make run-sources</code> runs',
        Saves: 'The original files, then each list as a CSV in the shared format',
        'If it fails': 'A supplier that can’t be read stops with an error. A damaged email attachment is skipped and recorded',
        Code: '<code>sources/</code>',
      },
    },
    timer: {
      x: 0, y: 262, title: 'Timer', kind: 'EventBridge',
      about: 'Asks for the supplier’s API to be read again every five minutes.',
      facts: {
        Schedule: '<code>rate(5 minutes)</code>',
        Code: '<code>infra/events.tf</code>',
      },
    },
    poller: {
      x: 222, y: 262, title: 'API reader', kind: 'Lambda: api-poller', style: 'lambda',
      about: 'Reads the sixth supplier, 100 products to a page, and renames its fields to the shared format.',
      facts: {
        'Starts when': 'The timer fires, or <code>make run-sources</code> runs',
        'If it fails': 'Each page is tried up to three times. Page 2 fails once on purpose in every run, to show this',
        Code: '<code>lambdas/api_poller/</code>',
      },
    },
    s3: {
      x: 222, y: 126, title: 'Supplier files', kind: 'S3: raw-supplier-data',
      about: 'Keeps every original as it arrived, beside the CSV the pipeline reads. It also holds the shop’s catalogue.',
      facts: {
        'Sets off': 'The clean-up Lambda, when a CSV lands in one of the six supplier folders',
        Originals: 'Stored under <code>originals/</code>, which doesn’t set anything off',
        Code: '<code>infra/s3.tf</code>',
      },
    },
    ingest: {
      x: 444, y: 126, title: 'Clean up', kind: 'Lambda: ingest', style: 'lambda',
      about: 'Checks every row and turns every price into pounds.',
      facts: {
        'Starts when': 'A new CSV lands in S3',
        Saves: 'Good rows to <code>products</code>, and a count to <code>runs</code>',
        'If a row is bad': 'Only that row is rejected, with a reason',
        Code: '<code>lambdas/ingest/</code>, <code>shared/pipeline_shared/normalize.py</code>',
      },
    },
    rejected: {
      x: 444, y: 8, title: 'Rejected rows', kind: 'S3: rejected/',
      about: 'Rows it couldn’t use, kept with the reason, such as “missing price”. In the demo, 8 of 1,174 rows end up here.',
      facts: {
        Code: '<code>lambdas/ingest/handler.py</code>',
      },
    },
    products: {
      x: 666, y: 126, title: 'Products', kind: 'DynamoDB: products',
      about: 'One record for each supplier’s product. The ID is the supplier and its item number, so a repeat updates the same record.',
      facts: {
        'Sets off': 'Match and score, through a DynamoDB stream',
        Batches: 'Up to 100 changes, or after 2 seconds',
        Code: '<code>infra/dynamodb.tf</code>',
      },
    },
    score: {
      x: 888, y: 126, title: 'Match and score', kind: 'Lambda: profitability', style: 'lambda',
      about: 'Finds the product in the shop’s catalogue, applies a person’s answer if there is one, then works out the profit. It scores eight products at once.',
      facts: {
        'Starts when': 'A product or a decision changes',
        'How it matches': 'Written rules and no AI. It asks a person when it isn’t sure',
        Code: '<code>lambdas/profitability/</code>, <code>shared/pipeline_shared/matching.py</code>',
      },
    },
    market: {
      x: 888, y: 8, title: 'Sales and fees', kind: 'stand-in services', style: 'out',
      about: 'Local stand-ins for two services: Keepa for sales, and Amazon’s Seller API for fees and restricted products. The sales and fee figures are made up, and the requests are simpler than the real ones.',
      facts: {
        Code: '<code>mocks/keepa/</code>, <code>mocks/spapi/</code>',
      },
    },
    results: {
      x: 1110, y: 126, title: 'Results', kind: 'DynamoDB: profitability',
      about: 'The match, every cost, the verdict and the reason for it.',
      facts: {
        'Safe from clashes': 'Each result has a revision number, so an older one can’t replace a newer one',
        Code: '<code>infra/dynamodb.tf</code>',
      },
    },
    alert: {
      x: 1110, y: 8, title: 'New Buy alert', kind: 'SNS: new-buy-alerts',
      about: 'Sends a message when a product has just become a Buy. A product that stays a Buy isn’t announced again.',
      facts: {
        'Who gets it': 'Nobody is subscribed in the demo',
        Code: '<code>infra/lambdas.tf</code>',
      },
    },
    dash: {
      x: 1110, y: 262, title: 'Dashboard', kind: 'FastAPI and React', style: 'out',
      about: 'Where a person sees the results and answers questions about uncertain matches and prices.',
      facts: {
        'Runs with': '<code>make dashboard</code>',
        Code: '<code>dashboard/</code>',
      },
    },
    decisions: {
      x: 888, y: 262, title: 'Decisions', kind: 'DynamoDB: decisions',
      about: 'What a person answered: Same, Different, Not sure or a corrected price. Earlier answers are kept, so it can be undone.',
      facts: {
        'Sets off': 'Match and score, for that one product',
        Code: '<code>infra/dynamodb.tf</code>, <code>shared/pipeline_shared/decisions.py</code>',
      },
    },
    failed: {
      x: 555, y: 262, title: 'Failed events', kind: 'SQS: two queues',
      about: 'Events that clean-up or scoring couldn’t handle after three tries. They wait here until someone runs them again.',
      facts: {
        'Run again with': '<code>make redrive</code>',
        'Time limit': '24 hours for scoring, because DynamoDB only keeps its changes that long',
        Queues: '<code>ingest-dlq</code>, <code>profitability-dlq</code>',
        Code: '<code>scripts/redrive.py</code>',
      },
    },
  };
  const arrows = {
    'readers-s3': { path: 'M168 157H216', label: 'files', x: 192, y: 147 },
    'timer-poller': { path: 'M168 293H216' },
    'poller-s3': { path: 'M306 262V194', label: 'saves', x: 306, y: 232 },
    's3-ingest': { path: 'M390 157H438', label: 'starts', x: 414, y: 147 },
    'ingest-rejected': { path: 'M528 126V76', label: 'bad rows', x: 528, y: 104 },
    'ingest-products': { path: 'M612 157H660', label: 'saves', x: 636, y: 147 },
    'products-score': { path: 'M834 157H882', label: 'stream', x: 858, y: 147 },
    'score-market': { path: 'M972 126V76', label: 'asks', x: 972, y: 104 },
    'score-results': { path: 'M1056 157H1104', label: 'saves', x: 1080, y: 147 },
    'score-alert': { path: 'M1040 126C1048 80 1066 39 1104 39', label: 'Buy', x: 1066, y: 80 },
    'results-dash': { path: 'M1194 188V256', label: 'shows', x: 1194, y: 226 },
    'dash-decisions': { path: 'M1110 293H1062', label: 'saves', x: 1086, y: 283 },
    'decisions-score': { path: 'M1000 262V194', label: 'stream', x: 1000, y: 232 },
    'ingest-failed': { path: 'M528 188V224H610V256', label: 'fails', x: 569, y: 217 },
    'score-failed': { path: 'M930 188V224H670V256', label: 'fails', x: 800, y: 217 },
  };
  const steps = [
    {
      name: 'Arrive', parts: ['readers', 's3'],
      arrows: ['readers-s3'],
      title: 'The supplier’s website lists the Samsung at £27.31',
      about: 'The reader saves the web page as it was, then writes the product as one row in the same format every supplier ends up in. The product and its shop price are real. The supplier and its cost are made up.',
      caption: 'Part of its row in the shared CSV',
      example: [
        'supplier       Northgate-Web',
        'source         scrape',
        'item_number    NGW-0136',
        'name           Samsung Black Combo DVD/VHS Player - DVDV9800',
        'price          27.31',
        'currency       GBP',
        'weight_kg      0.223',
        'original_file  …/001519_page_0007.html',
        'original_row   16',
      ],
    },
    {
      name: 'Clean up', parts: ['s3', 'ingest', 'products', 'rejected'],
      arrows: ['s3-ingest', 'ingest-rejected', 'ingest-products'],
      title: 'Saving the file starts the clean-up',
      about: 'Every row is checked. This one is fine, so it becomes a product. On the same website, NGW-9999 has no price and is rejected with a reason.',
      caption: 'Saved in products',
      example: [
        '{',
        '  "product_id": "Northgate-Web#NGW-0136",',
        '  "unit_cost_gbp": 27.31,',
        '  "moq": 20,',
        '  "needs_review": false',
        '}',
        '',
        'Rejected: NGW-9999, "missing price"',
      ],
    },
    {
      name: 'Match', parts: ['products', 'score'],
      arrows: ['products-score'],
      title: 'The new product starts the matching',
      about: 'The shop writes the model number as DVD-V9800 and the supplier writes DVDV9800. The rules treat them as the same, and nothing else in the names disagrees.',
      caption: 'The match',
      example: [
        '{',
        '  "outcome": "matched",',
        '  "match_reason": "Same model number: DVDV9800",',
        '  "shop_product": {',
        '    "name": "Samsung DVD-V9800 DVD/VCR Combo Player…",',
        '    "price_gbp": 67.20',
        '  }',
        '}',
      ],
    },
    {
      name: 'Score', parts: ['score', 'market'],
      arrows: ['score-market'],
      title: 'Costs come off the shop price',
      about: 'It looks up the product’s sales, fees and any restrictions, then works out what is left.',
      caption: 'The sums',
      example: [
        'Shop price             £67.20',
        'Product cost          −£27.31',
        'Shipping               −£0.62',
        'Tax and duty           −£6.83',
        'Selling fees          −£11.96',
        'Returns, storage       −£2.17',
        '                      -------',
        'Profit                 £18.31',
      ],
    },
    {
      name: 'Decide', parts: ['score', 'results', 'alert', 'dash'],
      arrows: ['score-results', 'score-alert', 'results-dash'],
      title: 'It’s a Buy',
      about: 'It passes all four Buy limits, so the result is saved and an alert is sent. The dashboard reads it from there.',
      caption: 'Saved in profitability',
      example: [
        '{',
        '  "verdict": "BUY",',
        '  "verdict_reason": "all thresholds met",',
        '  "margin_pct": 0.2725,',
        '  "roi_pct": 0.5268,',
        '  "est_monthly_sales": 233,',
        '  "price_stability": 1.2544,',
        '  "revision": 1',
        '}',
      ],
    },
    {
      name: 'Ask a person', parts: ['dash', 'decisions', 'score', 'results'],
      arrows: ['dash-decisions', 'decisions-score', 'score-results', 'results-dash'],
      title: 'When it isn’t sure, it asks',
      about: 'The Samsung didn’t need this, but 418 other products do. The answer is saved and starts the scoring again for that one product. The new result shows within a few seconds.',
      caption: 'What an answer looks like',
      example: [
        '{',
        '  "product_id": "<supplier>#<item number>",',
        '  "question": "match",',
        '  "decision": "same",',
        '  "about": "<the suggested shop product>",',
        '  "decided_at": "<when>"',
        '}',
      ],
    },
    {
      name: 'If it fails', parts: ['ingest', 'score', 'failed'],
      arrows: ['ingest-failed', 'score-failed'],
      title: 'Failed work waits in a queue',
      about: 'If clean-up or scoring fails three times, the event goes to a queue. Once the problem is fixed, one command runs it again. Scoring has to be run again within 24 hours, because DynamoDB only keeps its changes that long.',
      caption: 'Run it again',
      example: ['make redrive'],
    },
  ];
  const buttons = document.getElementById('pipeline-steps');
  const map = document.getElementById('pipeline-map');
  const detail = document.getElementById('pipeline-detail');

  map.innerHTML = `<defs><marker id="pipeline-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="11" markerHeight="11" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z"/></marker></defs>${
    Object.entries(arrows).map(([id, arrow]) => `<g class="edge" data-arrow="${id}"><path d="${arrow.path}" marker-end="url(#pipeline-arrow)"/>${
      arrow.label ? `<text x="${arrow.x}" y="${arrow.y}" text-anchor="middle">${arrow.label}</text>` : ''}</g>`).join('')}${
    Object.entries(parts).map(([id, part]) => `<g class="node ${part.style || ''}" data-part="${id}" role="button" tabindex="0" aria-label="${part.title}, ${part.kind}" transform="translate(${part.x + 1} ${part.y})"><rect width="166" height="62" rx="6"/><text class="name" x="83" y="27" text-anchor="middle">${part.title}</text><text class="kind" x="83" y="48" text-anchor="middle">${part.kind}</text></g>`).join('')}`;
  buttons.innerHTML = steps.map((step, index) => `<li><button type="button">${index + 1}. ${step.name}</button></li>`).join('');
  const stepButtons = [...buttons.querySelectorAll('button')];

  function light(litParts, litArrows, pressed) {
    for (const node of map.querySelectorAll('.node')) {
      node.classList.toggle('on', litParts.includes(node.dataset.part));
      node.setAttribute('aria-pressed', String(node === pressed));
    }
    for (const edge of map.querySelectorAll('.edge')) edge.classList.toggle('on', litArrows.includes(edge.dataset.arrow));
    for (const button of stepButtons) button.setAttribute('aria-pressed', String(button === pressed));
  }

  function showStep(button) {
    const step = steps[stepButtons.indexOf(button)];
    light(step.parts, step.arrows, button);
    detail.innerHTML = `<div><h2>${step.title}</h2><p>${step.about}</p></div><div><p class="caption">${step.caption}</p><pre></pre></div>`;
    detail.querySelector('pre').textContent = step.example.join('\n');
  }

  function showPart(node) {
    const part = parts[node.dataset.part];
    light([node.dataset.part], [], node);
    detail.innerHTML = `<div><h2>${part.title}</h2><p>${part.about}</p></div><dl>${
      Object.entries(part.facts).map(([name, value]) => `<dt>${name}</dt><dd>${value}</dd>`).join('')}</dl>`;
  }

  buttons.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button) showStep(button);
  });
  buttons.addEventListener('keydown', event => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!move || event.altKey || event.ctrlKey || event.metaKey) return;
    const next = stepButtons[stepButtons.indexOf(event.target) + move];
    if (!next) return;
    next.focus();
    showStep(next);
  });
  map.addEventListener('click', event => {
    const node = event.target.closest('.node');
    if (node) showPart(node);
  });
  map.addEventListener('keydown', event => {
    const node = event.target.closest('.node');
    if (!node || !['Enter', ' '].includes(event.key)) return;
    event.preventDefault();
    showPart(node);
  });
  showStep(stepButtons[0]);
}
