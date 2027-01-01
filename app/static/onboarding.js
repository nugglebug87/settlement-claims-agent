(() => {
  'use strict';

  const STORAGE_KEY = 'settlement-onboarding-seen-v1';
  const steps = [
    {
      number: '01',
      title: 'Build your eligibility profile',
      copy: 'Add only facts that may affect eligibility, such as your state, relevant purchase, dates, or account history. Use Unknown whenever you are unsure. The app compares saved facts with each claim’s published rules.',
      view: 'profile',
      action: 'Set up my profile'
    },
    {
      number: '02',
      title: 'Choose discovery sources',
      copy: 'Connect official settlement administrators, court notices, government sources, or other reviewed public sources. A source must be configured and approved before it can run automatically.',
      view: 'sources',
      action: 'Review discovery sources'
    },
    {
      number: '03',
      title: 'Find and review claims',
      copy: 'Run Claim Finder against the sources you selected. Open each result, check the official website, deadline, eligibility terms, and proof requirements. A search result is a lead, not proof that you qualify.',
      view: 'overview',
      action: 'Open Claim Finder'
    },
    {
      number: '04',
      title: 'Prepare and review a claim',
      copy: 'For a verified open claim that matches your saved facts, prepare a claim packet. Check every answer, source excerpt, evidence reference, and legal statement. Changes require a fresh review.',
      view: 'overview',
      action: 'Review the claim workflow'
    },
    {
      number: '05',
      title: 'You control the final submission',
      copy: 'Approval applies only to the exact packet you reviewed. You complete signatures, certifications, identity checks, CAPTCHA, attachments, and final submission on the official administrator website. Record the actual confirmation afterward.',
      view: 'claims',
      action: 'View my claims'
    }
  ];

  function addStyles() {
    if (document.getElementById('onboarding-styles')) return;
    const style = document.createElement('style');
    style.id = 'onboarding-styles';
    style.textContent = `
      .onboarding-shell{max-width:680px}
      .onboarding-kicker{color:#cba878;font-size:9px;letter-spacing:2.4px;text-transform:uppercase;margin:8px 0}
      .onboarding-intro{font:400 25px/1.25 'Cormorant Garamond',Georgia,serif;color:#f0ddc3;margin:8px 0 12px}
      .onboarding-copy{color:#c7b5a8;font-size:12px;line-height:1.8;margin:0 0 20px}
      .onboarding-list{display:grid;gap:10px;margin:18px 0}
      .onboarding-step{display:grid;grid-template-columns:34px 1fr;gap:12px;padding:13px;border:1px solid #8c674333;background:#ffffff04;border-radius:5px}
      .onboarding-step-number{display:grid;place-items:center;width:30px;height:30px;border:1px solid #b58a5b66;color:#d7b88a;font:13px Georgia,serif}
      .onboarding-step h3{font:500 17px 'Cormorant Garamond',Georgia,serif;color:#ead5b8;margin:0 0 4px}
      .onboarding-step p{font-size:11px;line-height:1.7;color:#b8a69a;margin:0}
      .onboarding-safety{padding:13px 15px;border-left:2px solid #bd9160;background:#ffffff06;color:#d6c3ad;font-size:11px;line-height:1.75;margin:18px 0}
      .onboarding-actions{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-top:20px}
      .onboarding-actions .quiet{color:#c3ac99}
      .onboarding-progress{height:3px;background:#ffffff14;margin:14px 0 20px;overflow:hidden}
      .onboarding-progress span{display:block;height:100%;width:100%;background:linear-gradient(90deg,#77394b,#d0a66f)}
      @media(max-width:560px){.onboarding-intro{font-size:22px}.onboarding-step{padding:11px}.onboarding-actions{align-items:stretch}.onboarding-actions button{flex:1}}
    `;
    document.head.append(style);
  }

  function close() {
    const dialog = document.getElementById('dialog');
    if (dialog?.open) dialog.close();
  }

  function open() {
    const dialog = document.getElementById('dialog');
    const title = document.getElementById('dialog-title');
    const content = document.getElementById('dialog-content');
    if (!dialog || !title || !content) return;
    addStyles();
    title.textContent = 'Your first steps';
    content.innerHTML = `
      <section class="onboarding-shell" aria-labelledby="onboarding-welcome">
        <p class="onboarding-kicker">A guided start · private claims workspace</p>
        <h2 id="onboarding-welcome" class="onboarding-intro">Find opportunities. Check the facts. Stay in control.</h2>
        <p class="onboarding-copy">This workspace helps organize public settlement opportunities, compare published eligibility rules with facts you provide, and prepare claim paperwork for your review.</p>
        <div class="onboarding-progress" aria-label="Five onboarding steps"><span></span></div>
        <div class="onboarding-list">
          ${steps.map(step => `
            <article class="onboarding-step">
              <span class="onboarding-step-number">${step.number}</span>
              <div><h3>${step.title}</h3><p>${step.copy}</p></div>
            </article>
          `).join('')}
        </div>
        <div class="onboarding-safety"><strong>Important:</strong> No claim is submitted automatically. Search matches do not establish eligibility. You review the official terms, verify every answer, personally accept any legal declaration, and complete final submission yourself.</div>
        <div class="onboarding-actions">
          <button type="button" class="quiet" data-onboarding-dismiss>Skip for now</button>
          <button type="button" class="primary" data-onboarding-go="profile">Start with my profile <span>→</span></button>
        </div>
      </section>`;
    if (!dialog.open) dialog.showModal();
    try { localStorage.setItem(STORAGE_KEY, '1'); } catch (_) { /* Private browsing may block storage. */ }
  }

  document.addEventListener('click', event => {
    if (event.target.closest('[data-onboarding-open]')) {
      event.preventDefault();
      open();
      return;
    }
    if (event.target.closest('[data-onboarding-dismiss]')) {
      close();
      return;
    }
    const go = event.target.closest('[data-onboarding-go]');
    if (go) {
      const view = go.dataset.onboardingGo;
      close();
      document.querySelector(`[data-view="${view}"]`)?.click();
    }
  });

  window.startSettlementOnboarding = () => {
    let seen = false;
    try { seen = localStorage.getItem(STORAGE_KEY) === '1'; } catch (_) { /* Treat blocked storage as a first visit. */ }
    if (!seen) open();
  };
  window.openSettlementOnboarding = open;
})();
