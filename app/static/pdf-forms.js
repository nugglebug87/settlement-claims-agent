'use strict';

async function readPdfFile(input) {
  const file=input.files[0];
  if(!file || file.size>3*1024*1024)throw new Error('Choose an unsigned PDF up to 3 MB.');
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(',')[1]);
    reader.onerror=()=>reject(new Error('Could not read this PDF.'));
    reader.readAsDataURL(file);
  });
}

function pdfTargetEditor(field={}) {
  const p=field.pdf_target?.position||{};
  return `<fieldset class="pdf-target"><legend>PDF destination (optional)</legend><label>Interactive PDF field name<input class="pdf-name" maxlength="300" value="${esc(field.pdf_target?.field_name||'')}" placeholder="Exact name from the inspected PDF"></label><p class="fine">For a paper form, leave the field name empty and set a page position. Choose this answer below, then click its blank space on the page. Positions use points from the top-left.</p><div class="grid-2">${[['page','Page',1],['x','Left',0],['y','Top',0],['width','Width',160],['height','Height',14]].map(([key,label,value])=>`<label>${label}<input class="pdf-${key}" type="number" min="${key==='page'?1:0}" step="${key==='page'?1:0.1}" value="${esc(p[key]??value)}"></label>`).join('')}</div><label class="check"><input class="pdf-position-enabled" type="checkbox" ${field.pdf_target?.position?'checked':''}>Use this page position</label></fieldset>`;
}

function collectPdfTarget(row) {
  const name=$('.pdf-name',row).value.trim();
  if(name && $('.pdf-position-enabled',row).checked)throw new Error('Choose one interactive field or page position for each answer.');
  if(name)return {field_name:name};
  if(!$('.pdf-position-enabled',row).checked)return null;
  return {position:Object.fromEntries(['page','x','y','width','height'].map(key=>[key,Number($('.pdf-'+key,row).value)]))};
}

function attachPdfSetup(opportunity, getRetrievedPdf=()=>null) {
  let digest=opportunity.provenance.pdf_sha256||null;
  const source=$('#pdf-source');
  const button=$('#inspect-pdf');
  button.onclick=async()=>{
    button.disabled=true;
    source.disabled=true;
    try {
      const encoded=source.files.length ? await readPdfFile(source) : (getRetrievedPdf() || await readPdfFile(source));
      const info=await api('/pdf/inspect','POST',{pdf_base64:encoded});
      if(!button.isConnected || !state.csrf)return;
      digest=info.sha256;
      $('#pdf-details').textContent=`${info.pages.length} pages. Interactive fields: ${info.fields.map(f=>f.name+' ('+f.kind+')').join(', ')||'None; use page positions.'}`;
      $('#pdf-pages').innerHTML=info.pages.map(page=>`<figure><figcaption>Page ${page.page}</figcaption><img class="pdf-page-image" data-page="${page.page}" src="${page.image}" alt="Source claim form page ${page.page}"><details><summary>Extracted page text</summary><p class="fine">Check the original page for complete instructions and certifications.</p><pre>${esc(page.text||'No text layer found. Review the page image and map answers manually.')}</pre></details></figure>`).join('');
      $$('.pdf-page-image').forEach(image=>image.onclick=e=>{
        const rows=$$('.rule-entry',$('#mapped-fields'));
        const selected=rows[Number($('#pdf-placement-field').value)];
        if(!selected){toast('Choose an answer to position first.');return;}
        const page=info.pages.find(p=>p.page===Number(image.dataset.page));
        const bounds=image.getBoundingClientRect();
        $('.pdf-page',selected).value=page.page;
        $('.pdf-x',selected).value=((e.clientX-bounds.left)/bounds.width*page.width).toFixed(1);
        $('.pdf-y',selected).value=((e.clientY-bounds.top)/bounds.height*page.height).toFixed(1);
        $('.pdf-name',selected).value='';
        $('.pdf-position-enabled',selected).checked=true;
        toast('Position set. Review the width and the generated draft before approving.');
      });
    } catch(error){toast(error.message);}finally{button.disabled=false;source.disabled=false;}
  };
  const updateChoices=()=>{
    $('#pdf-placement-field').innerHTML=$$('.rule-entry',$('#mapped-fields')).map((row,index)=>`<option value="${index}">${esc($('.mapped-label',row).value||'Answer '+(index+1))}</option>`).join('');
  };
  $('#mapped-fields').addEventListener('input',updateChoices);
  $('#mapped-fields').addEventListener('click',()=>setTimeout(updateChoices,0));
  $('#add-mapped-field').addEventListener('click',()=>setTimeout(updateChoices,0));
  updateChoices();
  return ()=>digest;
}

function pdfDraftDialog(claim) {
  const cached=state.officialPdf;
  const cachedMatches=cached?.opportunityId===claim.opportunity_id&&cached.sha256===claim.packet.pdf_sha256;
  modal('Generate an unsigned PDF draft',`<p>${esc(claim.packet.title)}</p><p>${cachedMatches?'The retrieved official PDF is ready for this draft.':'Choose the exact blank PDF used to review this packet.'} The app processes it in memory and returns an unsigned draft. It does not save the uploaded PDF or sign, certify, or submit it.</p><p class="fine">Review every completed page and all attachments before approval. A PDF draft does not include evidence files.</p><form id="pdf-export-form">${cachedMatches?'<p class="fine">Using the PDF retrieved and reviewed for this claim.</p>':'<label>Original blank PDF<input id="pdf-export-source" type="file" accept="application/pdf,.pdf" required></label>'}<button type="submit" class="primary">Preview unsigned PDF draft</button><div class="pdf-draft-preview"></div><button type="button" id="return-to-claim" class="secondary">Back to claim review</button></form>`);
  $('#return-to-claim').onclick=()=>showClaim(claim.id);
  $('#pdf-export-form').onsubmit=e=>{e.preventDefault();submit(e.target,async()=>{
    const encoded=cachedMatches?cached.pdf_base64:await readPdfFile($('#pdf-export-source'));
    const preview=$('.pdf-draft-preview',e.target);
    preview.replaceChildren();
    const result=await api(`/claims/${claim.id}/pdf?preview=true`,'POST',{pdf_base64:encoded});
    if(!e.target.isConnected || !state.csrf)return;
    const url=result.download_url;
    const link=document.createElement('a');link.href=url;link.download=`claim-${claim.id}-unsigned-draft.pdf`;link.className='text-link';link.textContent='Save unsigned PDF draft';
    preview.innerHTML=result.pages.map(page=>`<figure><figcaption>Page ${page.page}</figcaption><img class="pdf-page-image" src="${page.image}" alt="Unsigned draft page ${page.page}"></figure>`).join('');
    preview.prepend(link);
    toast('Review every filled page before approval. The save link is valid for two minutes.');
  });};
}
