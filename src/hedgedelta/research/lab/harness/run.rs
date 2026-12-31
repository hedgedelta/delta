// Reads the days one by one and asks the predictor. The days after today are not in memory yet.
fn main() {
    use std::io::{Read, Write};
    let args: Vec<String> = std::env::args().collect();
    let mut f = std::io::BufReader::with_capacity(1 << 20, std::fs::File::open(&args[1]).expect("the file with the days"));
    let mut out = std::io::BufWriter::new(std::fs::File::create(&args[2]).expect("the file for the answers"));
    let ahead: usize = args[3].parse().unwrap();
    let mut b4 = [0u8; 4];
    let mut int = |f: &mut std::io::BufReader<std::fs::File>| -> i32 { f.read_exact(&mut b4).expect("the file ends too early"); i32::from_le_bytes(b4) };
    int(&mut f);
    let (shares, days, many, longest) = (int(&mut f) as usize, int(&mut f) as usize, int(&mut f) as usize, int(&mut f) as usize);
    assert_eq!(many, LAB_FIELDS, "the data does not fit the program");
    let mut names = Vec::new();
    for _ in 0..shares { let mut b = [0u8; 32]; f.read_exact(&mut b).unwrap(); names.push(String::from_utf8_lossy(&b).trim_end_matches('\0').to_string()); }
    let mut cols: Vec<Vec<Vec<f64>>> = (0..shares).map(|_| (0..=many).map(|_| Vec::with_capacity(longest)).collect()).collect();
    let line = 8 + 8 * many;
    let mut block = vec![0u8; line * shares];
    let mut told = std::time::Instant::now();
    for k in 0..days {
        let (today, _, here) = (int(&mut f), int(&mut f), int(&mut f));
        let mut asked = Vec::new();
        let block = &mut block[..line * here as usize];
        f.read_exact(block).expect("the file ends too early");
        for b in block.chunks_exact(line) {
            let (s, ask) = (i32::from_le_bytes(b[..4].try_into().unwrap()) as usize, i32::from_le_bytes(b[4..8].try_into().unwrap()));
            cols[s][0].push(today as f64);
            for (c, v) in b[8..].chunks_exact(8).enumerate() { cols[s][c + 1].push(f64::from_le_bytes(v.try_into().unwrap())); }
            if ask != 0 { asked.push(s); }
        }
        for s in asked { let y = predict(&lab_bind(&cols[s], s, &names[s], today, ahead)); out.write_all(&y.to_le_bytes()).unwrap(); }
        if told.elapsed().as_millis() > 500 { told = std::time::Instant::now(); eprintln!("\x01{} {}", k + 1, days); }
    }
}
