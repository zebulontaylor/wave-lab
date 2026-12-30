`timescale 1ns/1ps

module binary_dot_wave (
    input  logic       clk,
    input  logic [7:0] a, b,
    input  logic [2:0] bias,
    output logic [3:0] result
);
    logic [7:0] a_q, b_q, equal_bits;
    logic [2:0] bias_q, low_count, high_count;

    assign equal_bits = a_q ~^ b_q;
    assign low_count  = equal_bits[0] + equal_bits[1] + equal_bits[2] + equal_bits[3];
    assign high_count = equal_bits[4] + equal_bits[5] + equal_bits[6] + equal_bits[7];

    always_ff @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        bias_q <= bias;
        result <= low_count + high_count + bias_q;
    end
endmodule
