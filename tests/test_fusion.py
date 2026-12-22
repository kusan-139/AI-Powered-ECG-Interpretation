"""Small contract checks that never train on or score a study waveform."""
import numpy as np
import torch

from src.study import fusion, models, train


def test_candidate_registry_scoped_to_new_experiment():
    configs, path = models.CONFIGS, train.ROOT
    with fusion.study_scope():
        assert train.ROOT == fusion.OUT and train.ROOT != path
        assert len(fusion.CONFIGS) == 30
        for a, rate in fusion.PAIRS:
            model = models.Classifier(a,rate,"age_sex").eval()
            with torch.no_grad():
                output = model(torch.ones(1,12,rate*10), torch.zeros(1,12))
            assert output.shape == (1,5)
    assert models.CONFIGS is configs and train.ROOT == path
    assert ("bilstm",500,"age_sex") not in configs


def test_winners_pool_seeds_and_break_ties_without_test_data():
    records = {models.key(a,r,m,s):dict(labels_correct=91, exact_correct=12, ecgs=20)
               for a,r,m in fusion.CONFIGS for s in fusion.SEEDS}
    assert fusion.choose(records)["common"] == "age_sex"
    records["resnet1d-500-both-42"]["labels_correct"] = 96
    records["resnet1d-500-both-43"]["labels_correct"] = 85
    records["resnet1d-500-weight-43"]["exact_correct"] = 13
    records["transformer-100-height-42"]["labels_correct"] = 93
    result = fusion.choose(records)
    assert result["by_pair"]["resnet1d-500"] == "weight"
    assert result["by_pair"]["transformer-100"] == result["common"] == "height"


def test_accuracy_includes_empty_decisions_and_bootstraps_patients():
    truth = np.eye(5,dtype=bool)[:3]
    before = np.zeros_like(truth)
    weights = fusion.bootstrap_weights(["a","a","b"])
    np.testing.assert_array_equal(weights[:,0],weights[:,1])
    np.testing.assert_allclose(weights.sum(1),1)
    result = fusion.compare(truth,before,truth,weights)
    np.testing.assert_allclose([result["labelwise_before_pct"],result["labelwise_after_pct"],
                                result["labelwise_change_pp"],result["exact_change_pp"]],[80,100,20,100])
    assert result["exact_low_pp"] == result["exact_high_pp"] == 100


def test_comparison_report_contains_each_seed_and_interval():
    from src.study.verify_fusion import FIELDS, NAMES, render_html

    truth = np.eye(5,dtype=bool)
    metrics = fusion.compare(truth,truth,np.zeros_like(truth),fusion.bootstrap_weights(list("abcde")))
    rows = [dict(architecture=a,rate=r,seed=s,mode="weight",pair_winner=True,common_winner=True,**metrics)
            for a,r in fusion.PAIRS for s in fusion.SEEDS]
    html = render_html(dict(results=rows,winners={"common":"weight"}),NAMES,FIELDS)
    assert html.count("<svg ") == 48
    assert html.count("bilstm-500-weight-43/report.json") == 4
    assert "80.00%" in html and "-20.00" in html and "-100.00" in html
    assert "https://" not in html and "<script" not in html
