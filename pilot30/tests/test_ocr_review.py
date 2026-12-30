"""Version-bound follow-up must fail closed and preserve original recognition streams."""
import csv
from pathlib import Path
import json
from types import SimpleNamespace

import pytest

from pilot30.ocr_review import apply_review, inside, page_id, sha, write_json
from pilot30.collection_batch import MaterialCollection


def test_relative_paths_cannot_escape_project(tmp_path):
    assert inside(tmp_path,"outputs/review").is_relative_to(tmp_path)
    with pytest.raises(ValueError,match="escapes"):
        inside(tmp_path,"../outside")
    with pytest.raises(ValueError,match="Invalid"):
        page_id("../bad",1)


def review_fixture(tmp_path):
    import hashlib
    root=tmp_path/'project';destination=root/'outputs/ocr/revision'
    (destination/'before/pages').mkdir(parents=True)
    (destination/'candidates').mkdir()
    raw=root/'data/raw/test.pdf';raw.parent.mkdir(parents=True);raw.write_bytes(b'SYNTHETIC ONLY PDF BYTES')
    digest=hashlib.sha256(raw.read_bytes()).hexdigest()
    identifier=page_id(digest,1)
    cache=root/'data/interim/cache/page_0001.json'
    before=dict(file_hash=digest,page=1,text='bad OCR',text_sha256=sha('bad OCR'),
                native_text='native',ocr_text='bad OCR',word_count=2,mean_confidence=30,
                low_confidence_word_fraction=.5,status='ocr_low_confidence_review',
                review_status='not_reviewed',tsv_file='')
    write_json(cache,before)
    write_json(destination/'before/pages'/(identifier+'.json'),before)
    row=dict(id=identifier,excel_row=2,ticker='TEST',fiscal_year='2024',document_type='annual',
             page=1,file_hash=digest,original_text_sha256=before['text_sha256'],
             source_pdf='data/raw/test.pdf',original_page_json='data/interim/cache/page_0001.json',submitted_basis='PDF only')
    write_json(destination/'review_manifest.json',dict(pages=[row]))
    observed=dict(id=identifier,original_text_sha256=before['text_sha256'],choice='manual',manual_text='Correct source text',
                  outcome='sparse_text_transcribed',visual_scope='visible main text',note='Synthetic fixture')
    write_json(destination/'visual_observations.json',{'2':observed})
    write_json(destination/'candidates'/(identifier+'.json'),dict(original_text_sha256=before['text_sha256'],candidates=[]))
    index=root/'outputs/ocr/document_index.csv'
    with index.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=['file_hash']);writer.writeheader();writer.writerow({'file_hash':digest})
    return root,destination,cache,before


def test_facing_pages_use_independent_rotations(tmp_path, monkeypatch):
    from pilot30 import ocr_review

    root = tmp_path / "project"
    destination = root / "outputs/ocr/spread"
    for directory in ("before/pages", "images", "candidates"):
        (destination / directory).mkdir(parents=True)
    source = root / "spread.pdf"
    pdf = ocr_review.fitz.open()
    pdf.new_page(width=216, height=90)
    pdf.save(source)
    pdf.close()
    digest = ocr_review.file_hash(source)
    row = dict(id=page_id(digest, 1), source_pdf=source.name, file_hash=digest,
               page=1, original_text_sha256=sha("bad OCR"))
    original = dict(text="bad OCR", text_sha256=sha("bad OCR"), word_count=2,
                    mean_confidence=30, low_confidence_word_fraction=.5)
    snapshot = destination / "before/pages" / (row["id"] + ".json")
    write_json(snapshot, original)

    def fake_engine(image, directory, settings, label, psm=3, dpi=400):
        # The left and right scans require opposite clockwise corrections.
        good = label in {"half0_probe90", "half1_probe270", "half0_final", "half1_final"}
        if label.endswith("_final"):
            assert image.size == (500, 600)
        return dict(text=label, word_count=10, mean_confidence=95 if good else 30,
                    low_confidence_word_fraction=0), b"synthetic"

    monkeypatch.setattr(ocr_review, "run_engine", fake_engine)
    ocr_review.recognize_page((root, destination, row, {}))
    result = json.loads((destination / "candidates" / (row["id"] + ".json")).read_text())
    assert result["errors"] == []
    split = next(c for c in result["candidates"] if c["label"] == "split_facing_pages_400")
    assert [h["rotation_clockwise"] for h in split["halves"]] == [90, 270]
    assert split["text"] == "half0_final\n\nhalf1_final"
    assert json.loads(snapshot.read_text()) == original


def test_manual_correction_preserves_ocr_and_never_approves_values(tmp_path):
    root,destination,cache,before=review_fixture(tmp_path)
    rows=apply_review(root,destination)
    after=json.loads(cache.read_text(encoding='utf-8'))
    assert after['text']=='Correct source text'
    assert after['ocr_text']==before['ocr_text']
    assert after['native_text']==before['native_text']
    assert after['followup_before']['text']==before['text']
    assert after['review_status']=='not_reviewed'
    assert rows[0]['financial_cell_validation']=='not_performed'
    assert rows[0]['active_document'] is True
    apply_review(root,destination)  # deterministic resume
    assert json.loads(cache.read_text(encoding='utf-8'))==after


def test_stale_decision_does_not_mutate_cache(tmp_path):
    root,destination,cache,before=review_fixture(tmp_path)
    observations=json.loads((destination/'visual_observations.json').read_text(encoding='utf-8'))
    observations['2']['original_text_sha256']='stale'
    write_json(destination/'visual_observations.json',observations)
    with pytest.raises(ValueError,match='bound to another'):
        apply_review(root,destination)
    assert json.loads(cache.read_text(encoding='utf-8'))==before


def test_quarantined_document_never_receives_active_correction(tmp_path):
    root,destination,cache,before=review_fixture(tmp_path)
    (root/'outputs/ocr/document_index.csv').write_text('file_hash\n',encoding='utf-8')
    rows=apply_review(root,destination)
    assert rows[0]['agent_review_outcome']=='quarantined_wrong_company'
    assert json.loads(cache.read_text(encoding='utf-8'))==before


def test_rejected_collection_candidate_cannot_be_downloaded_again():
    collection=object.__new__(MaterialCollection)
    collection.metadata=[]
    collection.candidates=[dict(ticker='TEST',document_id='bad',classification_status='rejected_wrong_company')]
    # No network/client fields needed: rejected rows must be excluded first.
    collection.download('TEST')
    assert collection.metadata==[]


def secondary_fixture(tmp_path):
    from pilot30.common import file_hash
    root,destination,cache,before=review_fixture(tmp_path)
    row=json.loads((destination/'review_manifest.json').read_text())['pages'][0]
    evidence=destination/'candidates/evidence.json'
    write_json(evidence,dict(id=row['id'],file_hash=row['file_hash'],page=1,confidence_unit='line'))
    candidate=dict(label='line_model',engine='rapidocr',text='Recovered source text',
                   text_sha256=sha('Recovered source text'),confidence_unit='line',
                   evidence_path=evidence.relative_to(root).as_posix(),evidence_sha256=file_hash(evidence))
    write_json(destination/'candidates'/(row['id']+'.json'),dict(original_text_sha256=before['text_sha256'],candidates=[candidate]))
    observations=json.loads((destination/'visual_observations.json').read_text())
    observations['2']['choice']='line_model'
    write_json(destination/'visual_observations.json',observations)
    return root,destination,cache,before,evidence


def test_secondary_line_scores_do_not_replace_word_confidence(tmp_path):
    root,destination,cache,before,evidence=secondary_fixture(tmp_path)
    apply_review(root,destination)
    after=json.loads(cache.read_text())
    assert after['text']=='Recovered source text'
    for field in ['native_text','ocr_text','mean_confidence','word_count','tsv_file','status']:
        assert after[field]==before[field]
    assert after['auxiliary_recognition']['confidence_unit']=='line'
    assert after['review_status']=='not_reviewed'


def test_corrupt_secondary_evidence_fails_before_cache_mutation(tmp_path):
    root,destination,cache,before,evidence=secondary_fixture(tmp_path)
    evidence.write_text('{}')
    with pytest.raises(ValueError,match='evidence checksum'):
        apply_review(root,destination)
    assert json.loads(cache.read_text())==before


def test_refinement_preserves_history_and_unresolved_regions(tmp_path):
    root,destination,cache,before=review_fixture(tmp_path)
    before['followup_review']={'revision':'previous','outcome':'residual_text_errors'}
    write_json(cache,before)
    identifier=next((destination/'before/pages').glob('*.json'))
    write_json(identifier,before)
    observed=json.loads((destination/'visual_observations.json').read_text())
    observed['2'].update(outcome='source_limited_transcription',has_unresolved_text=True,
                         unresolved_regions=['Small certificate serial number'])
    write_json(destination/'visual_observations.json',observed)
    rows=apply_review(root,destination)
    after=json.loads(cache.read_text())
    assert after['followup_history']==[before['followup_review']]
    assert after['followup_review']['has_unresolved_text'] is True
    assert rows[0]['has_unresolved_text'] is True
    assert rows[0]['financial_cell_validation']=='not_performed'
    apply_review(root,destination)
    assert json.loads(cache.read_text())==after


def test_unapproved_supporting_mapping_fails_without_cache_mutation(tmp_path):
    from pilot30.common import file_hash
    root,destination,cache,before,evidence=secondary_fixture(tmp_path)
    support_pdf=root/'data/raw/support.pdf';support_pdf.write_bytes(b'OTHER SYNTHETIC PDF')
    support={'support':{'path':'data/raw/support.pdf','sha256':file_hash(support_pdf)},
             'support_page':1,'mapping_approval':'pending'}
    details=json.loads(evidence.read_text());details['supporting_source']=support;write_json(evidence,details)
    candidate_path=next(p for p in (destination/'candidates').glob('*.json') if p!=evidence)
    data=json.loads(candidate_path.read_text())
    data['candidates'][0].update(supporting_source=support,evidence_sha256=file_hash(evidence))
    write_json(candidate_path,data)
    with pytest.raises(ValueError,match='visual confirmation'):
        apply_review(root,destination)
    assert json.loads(cache.read_text())==before
