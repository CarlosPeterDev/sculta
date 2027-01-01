use sculta_core::Scene;
use sculta_lang::{eval_script, Dialect};

#[test]
fn multiline_expression_macro_returns_list_value() {
    let script = r#"
def _station(xr, xf, hw, cr, cf) = [
    (xr, -hw + cr),
    (xr + cr * 0.35, -hw + cr * 0.35),
    (xr + cr, -hw),
    (xf - cf, -hw),
    (xf - cf * 0.35, -hw + cf * 0.35),
    (xf, -hw + cf),
    (xf, hw - cf),
    (xf - cf * 0.35, hw - cf * 0.35),
    (xf - cf, hw),
    (xr + cr, hw),
    (xr + cr * 0.35, hw - cr * 0.35),
    (xr, hw - cr),
]
point_count = len(_station(-2.0, 2.0, 1.0, 0.2, 0.3))
"#;
    let mut scene = Scene::new();
    eval_script(&mut scene, Dialect::Pipe, script)
        .expect("multiline expression-bodied macro should parse and evaluate");

    assert_eq!(scene.scalars().get("point_count").copied(), Some(12.0));
}
