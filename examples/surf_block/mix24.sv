// Mix three byte lanes into one byte plus the inverted parity of the last lane.
module mix24 (
    input  logic       clk,
    input  logic [7:0] a, b, c,
    output logic [8:0] result
);
    logic [7:0] aq, bq, cq;
    wire [7:0] pair = aq ^ bq;
    wire [7:0] mixed = pair ^ {pair[4:0], pair[7:5]} ^ {cq[2:0], cq[7:3]};

    always_ff @(posedge clk) begin
        aq <= a;
        bq <= b;
        cq <= c;
        result <= {~^cq, mixed ^ 8'h96};
    end
endmodule
